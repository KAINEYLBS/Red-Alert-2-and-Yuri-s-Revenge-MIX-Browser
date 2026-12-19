from __future__ import annotations

from concurrent.futures import Executor
import os
from collections import OrderedDict
from fractions import Fraction
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QCoreApplication,
    QItemSelectionModel,
    QModelIndex,
    QPoint,
    QRect,
    QSize,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QStyle,
    QStyleOptionViewItem,
    QSpinBox,
    QStyledItemDelegate,
    QListView,
    QVBoxLayout,
    QWidget,
)

from mix_browser.features.browser.asset_preview import (
    DEFAULT_SHP_SHADOW_COLOR,
    EntryPreviewResult,
    indexed_frame_image,
    indexed_shp_frame_with_shadow_image,
    normalize_shp_shadow_color,
)
from mix_browser.features.browser.animation_timing import (
    ANIMATION_LOOP_NONE,
    ANIMATION_EXPORT_AUTO,
    ANIMATION_EXPORT_FIXED_DURATION,
    ANIMATION_EXPORT_RA2_YR,
    ANIMATION_PLAYBACK_FIXED,
    ANIMATION_PLAYBACK_RA2_YR,
    DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
    DEFAULT_ANIMATION_FIXED_INTERVAL_MS,
    DEFAULT_ANIMATION_GAME_MODE,
    DEFAULT_ANIMATION_PLAYBACK_MODE,
    DEFAULT_ANIMATION_SPEED_LEVEL,
    DEFAULT_ANIMATION_LOOP_ENABLED,
    effective_animation_frame_rate,
    effective_frame_delay_playback_rate,
    animation_playback_rate,
    MAX_ANIMATION_FIXED_INTERVAL_MS,
    normalize_animation_loop_mode,
    normalize_animation_playback_preferences,
)
from mix_browser.features.browser.shp_sequences import is_shp_shadow_frame
from mix_browser.features.browser.entry_preview import EntryPreviewPane
from mix_browser.features.browser.shp_frame_export import (
    DEFAULT_MINIMUM_FRAME_DIGITS,
    MAX_MINIMUM_FRAME_DIGITS,
    MULTI_FRAME_SHP_FRAME_IMAGE_FORMATS,
    ShpFrameExportOptions,
    TRANSPARENT_SHP_FRAME_IMAGE_FORMATS,
    animation_export_frame_durations_ms,
    parse_frame_exclusion_ranges,
    resolve_shp_export_animation_sequence,
    selected_shp_frame_numbers_for_result,
    shp_frame_count_for_export,
    shp_frame_output_paths,
)
from mix_browser.features.browser.shp_frame_export_preferences import (
    SHP_FRAME_EXPORT_FORMAT_DEFAULTS,
    SHP_FRAME_EXPORT_FORMAT_PARAMETERS,
    SHP_FRAME_EXPORT_PREFERENCE_PREFIX,
    ShpFrameExportParameterSpec,
)
from mix_browser.features.browser.shp_sequences import (
    shp_frame_segment_timing_selections,
)
from mix_browser.shared.application_errors import ApplicationApiError
from mix_browser.shared.application_settings import (
    PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
    SHP_SEGMENTS_DISABLE_DROPDOWN_WHEEL_KEY,
    SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
    application_directory,
)
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox,
    ApplicationPushButton,
    ApplicationToolButton,
)
from mix_browser.shared.interaction_help import (
    InteractionHelpButton,
    InteractionHelpCatalog,
)
from mix_browser.shared.inline_message_frame import InlineMessageFrame
from mix_browser.shared.popup_controls import RoundedComboBox, RoundedMenu
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.section_group import create_section_group
from mix_browser.shared.user_preferences import UserPreferenceSettings
from mix_browser.shared.window_chrome import ApplicationDialog
from mix_browser.shared.task_progress_dialog import TaskProgressController


ShpExportSnapshot = tuple[str, EntryPreviewResult, int, bool, bool]
_PREFERENCE_PREFIX = SHP_FRAME_EXPORT_PREFERENCE_PREFIX
_PREVIEW_PREFERENCE_PREFIX = _PREFERENCE_PREFIX + "preview/"
_PREVIEW_COLUMN_WIDTH_GROWTH = 36


def _relative_directory_hint(path: str | Path) -> str:
    try:
        return os.path.relpath(Path(path).expanduser(), application_directory())
    except ValueError:
        return str(path)


class _FramePreviewModel(QAbstractListModel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._result: EntryPreviewResult | None = None
        self._palette_index = 0
        self._transparent_index = False
        self._combine_shadow_frames = False
        self._shadow_color = DEFAULT_SHP_SHADOW_COLOR
        self._frame_numbers: tuple[int, ...] = ()
        self._images: OrderedDict[int, QPixmap] = OrderedDict()
        self._frame_errors: dict[int, str] = {}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._frame_numbers)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        frame_index = index.row()
        if not 0 <= frame_index < len(self._frame_numbers):
            return None
        frame_number = self._frame_numbers[frame_index]
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._frame_errors.get(frame_number)
        if role == Qt.ItemDataRole.DisplayRole:
            return str(frame_number)
        if role == Qt.ItemDataRole.UserRole:
            return frame_number
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(180, 150)
        return None

    def set_preview(
        self,
        snapshot: ShpExportSnapshot | None,
        frame_numbers: tuple[int, ...],
        image_format: str,
        shadow_color: str = DEFAULT_SHP_SHADOW_COLOR,
    ) -> None:
        shadow_color = (
            normalize_shp_shadow_color(shadow_color)
            or DEFAULT_SHP_SHADOW_COLOR
        )
        if snapshot is None:
            result = None
            palette_index = 0
            transparent_index = False
            combine_shadow_frames = False
        else:
            (
                _source_name,
                result,
                palette_index,
                transparent_index,
                combine_shadow_frames,
            ) = snapshot
        transparent_index = (
            transparent_index
            and image_format.casefold() in TRANSPARENT_SHP_FRAME_IMAGE_FORMATS
        )
        frame_numbers_changed = frame_numbers != self._frame_numbers
        result_changed = result is not self._result
        render_state_changed = (
            result is not self._result
            or palette_index != self._palette_index
            or transparent_index != self._transparent_index
            or combine_shadow_frames != self._combine_shadow_frames
            or shadow_color != self._shadow_color
        )
        if not frame_numbers_changed and not render_state_changed:
            return

        if frame_numbers_changed:
            self.beginResetModel()
        self._result = result
        self._palette_index = palette_index
        self._transparent_index = transparent_index
        self._combine_shadow_frames = combine_shadow_frames
        self._shadow_color = shadow_color
        self._frame_numbers = frame_numbers
        if render_state_changed:
            self._images.clear()
        if result_changed:
            self._frame_errors.clear()
        if frame_numbers_changed:
            self.endResetModel()
        elif self._frame_numbers:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._frame_numbers) - 1, 0),
                [],
            )

    def frame_thumbnail(self, frame_number: int) -> QPixmap | None:
        if frame_number in self._frame_errors:
            return None
        cached = self._images.get(frame_number)
        if cached is not None:
            self._images.move_to_end(frame_number)
            return cached
        result = self._result
        if (
            result is None
            or not 0 <= self._palette_index < len(result.palettes)
            or not 1 <= frame_number <= len(result.frames)
        ):
            return None
        try:
            if self._combine_shadow_frames:
                frame_count = len(result.frames) // 2
                if frame_number > frame_count:
                    return None
                image = indexed_shp_frame_with_shadow_image(
                    result.frames[frame_number - 1],
                    result.frames[frame_count + frame_number - 1],
                    result.palettes[self._palette_index],
                    transparent_zero=self._transparent_index,
                    shadow_color=self._shadow_color,
                )
            else:
                shadow_mask = (
                    result.has_recognized_shp_shadow_layout
                    and is_shp_shadow_frame(
                        len(result.frames),
                        frame_number,
                    )
                )
                image = indexed_frame_image(
                    result.frames[frame_number - 1],
                    result.palettes[self._palette_index],
                    transparent_zero=self._transparent_index,
                    shadow_mask=shadow_mask,
                    shadow_color=self._shadow_color,
                )
        except (OSError, ValueError) as exc:
            self._frame_errors[frame_number] = str(exc)
            return None
        pixmap = QPixmap.fromImage(image).scaled(
            QSize(128, 104),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        self._images[frame_number] = pixmap
        if len(self._images) > 96:
            self._images.popitem(last=False)
        return pixmap

    def frame_error(self, frame_number: int) -> str | None:
        return self._frame_errors.get(frame_number)


class _TwoColumnFramePreviewView(QListView):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.ResizeMode.Fixed)
        self.setMovement(QListView.Movement.Static)
        self.setSpacing(0)
        self.setGridSize(QSize(180, 150))
        self.setUniformItemSizes(True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.update_grid_size()

    def update_grid_size(self) -> None:
        scrollbar_extent = max(
            self.verticalScrollBar().sizeHint().width(),
            self.style().pixelMetric(
                QStyle.PixelMetric.PM_ScrollBarExtent,
                None,
                self,
            ),
        )
        # Reserve the scrollbar width even while hidden to keep two columns stable.
        available_width = (
            self.width() - 2 * self.frameWidth() - scrollbar_extent - 4
        )
        cell_width = max(1, available_width // 2)
        grid_size = QSize(cell_width, 150)
        if self.gridSize() != grid_size:
            self.setGridSize(grid_size)

    def schedule_grid_size_update(self) -> None:
        QTimer.singleShot(0, self.update_grid_size)


class _FramePreviewDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        painter.save()
        styled_option = QStyleOptionViewItem(option)
        self.initStyleOption(styled_option, index)
        styled_option.text = ""
        style = (
            styled_option.widget.style()
            if styled_option.widget is not None
            else QApplication.style()
        )
        style.drawControl(
            QStyle.ControlElement.CE_ItemViewItem,
            styled_option,
            painter,
            styled_option.widget,
        )

        model = index.model()
        if not isinstance(model, _FramePreviewModel):
            painter.restore()
            return
        frame_number = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(frame_number, int):
            painter.restore()
            return
        cell = option.rect
        image_area = QRect(
            cell.left() + 6,
            cell.top() + 5,
            max(1, cell.width() - 12),
            max(1, cell.height() - 30),
        )
        pixmap = model.frame_thumbnail(frame_number)
        if pixmap is not None:
            target = QRect(QPoint(0, 0), pixmap.size())
            target.moveCenter(image_area.center())
            painter.drawPixmap(target, pixmap)
        elif model.frame_error(frame_number):
            warning = style.standardIcon(
                QStyle.StandardPixmap.SP_MessageBoxWarning
            ).pixmap(QSize(24, 24))
            target = QRect(QPoint(0, 0), warning.size())
            target.moveCenter(image_area.center())
            painter.drawPixmap(target, warning)

        label_area = QRect(
            cell.left() + 4,
            cell.bottom() - 23,
            max(1, cell.width() - 8),
            20,
        )
        text_role = (
            QPalette.ColorRole.HighlightedText
            if styled_option.state & QStyle.StateFlag.State_Selected
            else QPalette.ColorRole.Text
        )
        painter.setPen(styled_option.palette.color(text_role))
        painter.drawText(
            label_area,
            Qt.AlignmentFlag.AlignCenter,
            str(frame_number),
        )
        painter.restore()

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        return QSize(180, 150)


# @arch mix-browser.shp-frame-export-dialog component | en: Collects SHP frame export settings and previews the filtered frames | zh: 收集 SHP 帧导出设置并预览筛选后的帧
class ShpFrameExportDialog(ApplicationDialog):
    export_requested = Signal()
    animation_playback_preference_changed = Signal(str, str, int, int)
    animation_fixed_interval_preference_changed = Signal(int)
    animation_loop_mode_preference_changed = Signal(str)
    animation_loop_enabled_preference_changed = Signal(bool)
    game_config_version_changed = Signal(str)
    preview_background_custom_color_changed = Signal(str)
    shp_segment_dropdown_wheel_preference_changed = Signal(bool)
    shp_segment_presets_multi_select_preference_changed = Signal(bool)

    def __init__(
        self,
        source_name: str,
        result: EntryPreviewResult,
        preferences: dict[str, object],
        *,
        preview_width: int,
        preview_height: int,
        settings: UserPreferenceSettings,
        interaction_help: InteractionHelpCatalog,
        progress_controller: TaskProgressController | None = None,
        task_executor: Executor | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setModal(True)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setWindowTitle(self.tr("Export SHP Frames"))
        self._preview_width = max(320, int(preview_width))
        self._preview_height = max(160, int(preview_height))
        minimum_width = max(
            1120,
            self._preview_width + 684 + 3 * _PREVIEW_COLUMN_WIDTH_GROWTH,
        )
        target_height = max(520, self._preview_height + 120)
        self.setMinimumSize(minimum_width, target_height)
        self.resize(max(1220, minimum_width), target_height)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._settings = settings
        self._preferences = dict(preferences)
        self._source_name = source_name
        self._animation_playback_preferences = normalize_animation_playback_preferences(
            settings.value(
                "preview/animationPlayback/mode",
                DEFAULT_ANIMATION_PLAYBACK_MODE,
                type=str,
            ),
            settings.value(
                "preview/animationPlayback/gameMode",
                DEFAULT_ANIMATION_GAME_MODE,
                type=str,
            ),
            settings.value(
                "preview/animationPlayback/speedLevel",
                DEFAULT_ANIMATION_SPEED_LEVEL,
                type=int,
            ),
            settings.value(
                "preview/animationPlayback/customSpeedFps",
                DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
                type=int,
            ),
        )
        self._animation_fixed_interval_ms = settings.value(
            "preview/animationPlayback/fixedIntervalMs",
            DEFAULT_ANIMATION_FIXED_INTERVAL_MS,
            type=int,
        )
        self._animation_fixed_interval_ms = min(
            max(
                int(self._animation_fixed_interval_ms),
                1,
            ),
            MAX_ANIMATION_FIXED_INTERVAL_MS,
        )
        saved_loop_mode = settings.value(
            "preview/animationPlayback/loopMode",
            "",
            type=str,
        )
        self._animation_loop_mode = normalize_animation_loop_mode(
            saved_loop_mode
        )
        self._animation_loop_enabled = bool(
            self._preferences.get(
                "animation_loop_enabled",
                settings.value(
                    "preview/animationPlayback/loopEnabled",
                    False
                    if saved_loop_mode == ANIMATION_LOOP_NONE
                    else settings.value(
                        "preview/animationPlayback/autoLoop",
                        DEFAULT_ANIMATION_LOOP_ENABLED,
                        type=bool,
                    ),
                    type=bool,
                ),
            )
        )
        preview_background_mode = settings.value(
            _PREVIEW_PREFERENCE_PREFIX + "background/mode",
            "checkerboard",
            type=str,
        )
        if preview_background_mode not in {
            "checkerboard",
            "dark",
            "light",
            "green",
            "custom",
        }:
            preview_background_mode = "checkerboard"
        legacy_background_color_key = (
            _PREVIEW_PREFERENCE_PREFIX + "background/customColor"
        )
        legacy_background_color = settings.value(
            legacy_background_color_key,
            "#00a000",
            type=str,
        )
        preview_background_color = settings.value(
            PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
            legacy_background_color,
            type=str,
        )
        if not QColor(preview_background_color).isValid():
            preview_background_color = "#00a000"
        if (
            not settings.contains(PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY)
            and settings.contains(legacy_background_color_key)
        ):
            settings.set_preference(
                PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
                preview_background_color,
            )
        preview_shadow_color = normalize_shp_shadow_color(
            settings.value(
                _PREVIEW_PREFERENCE_PREFIX + "shpShadowColor",
                DEFAULT_SHP_SHADOW_COLOR,
                type=str,
            )
        ) or DEFAULT_SHP_SHADOW_COLOR
        self._preview_preferences = {
            "background_mode": preview_background_mode,
            "background_color": preview_background_color,
            "shadow_color": preview_shadow_color,
            "asset_boundaries": settings.value(
                _PREVIEW_PREFERENCE_PREFIX + "showAssetBoundaries",
                False,
                type=bool,
            ),
            "transparent_index": settings.value(
                _PREVIEW_PREFERENCE_PREFIX + "transparentIndexIsTransparent",
                False,
                type=bool,
            ),
            "palette_use_categories": settings.value(
                _PREVIEW_PREFERENCE_PREFIX + "paletteUseCategories",
                True,
                type=bool,
            ),
            "auto_play_shp_animations": settings.value(
                _PREVIEW_PREFERENCE_PREFIX + "autoPlay/shp_animations",
                False,
                type=bool,
            ),
            "exclude_empty_frames": settings.value(
                _PREVIEW_PREFERENCE_PREFIX + "excludeEmptyFrames",
                False,
                type=bool,
            ),
        }
        self._frame_count = shp_frame_count_for_export(
            result,
        )
        self._snapshot: ShpExportSnapshot | None = (
            source_name,
            result,
            result.default_palette_index,
            False,
            False,
        )
        numbering = self._preferences.get("numbering", "minimum-four")
        self._numbering_mode = (
            numbering if numbering in {"minimum-four", "fit"} else "minimum-four"
        )
        try:
            minimum_frame_digits = int(
                self._preferences.get(
                    "minimum_frame_digits",
                    DEFAULT_MINIMUM_FRAME_DIGITS,
                )
            )
        except (TypeError, ValueError):
            minimum_frame_digits = DEFAULT_MINIMUM_FRAME_DIGITS
        self._minimum_frame_digits = (
            minimum_frame_digits
            if 1 <= minimum_frame_digits <= MAX_MINIMUM_FRAME_DIGITS
            else DEFAULT_MINIMUM_FRAME_DIGITS
        )
        self._format_settings = {}
        for key, default in SHP_FRAME_EXPORT_FORMAT_DEFAULTS.items():
            value = self._preferences.get(key, default)
            if isinstance(default, bool):
                if isinstance(value, str):
                    value = value.strip().casefold() in {"1", "true", "yes", "on"}
                else:
                    value = bool(value)
            elif isinstance(default, int):
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    value = default
            else:
                value = str(value)
            self._format_settings[key] = value
        for spec in SHP_FRAME_EXPORT_FORMAT_PARAMETERS:
            key = spec.setting_name
            preference = spec.preference
            value = self._format_settings[key]
            if preference.editor == "integer":
                if not preference.minimum <= value <= preference.maximum:
                    self._format_settings[key] = preference.default
            elif preference.editor == "choice":
                valid_choices = {choice.value for choice in preference.choices}
                if value not in valid_choices:
                    self._format_settings[key] = preference.default
        self._selected_frame_numbers: tuple[int, ...] = ()
        self._export_validation_error: str | None = None
        self._export_running = False
        self._syncing_frame_selection = False
        self._suppress_filter_refresh = False
        self._syncing_excluded_frames_field = False
        self._manual_excluded_frame_numbers: set[int] = set()
        self._initial_preview_positioned = False

        layout = QVBoxLayout(self)
        content = QHBoxLayout()
        content_margins = content.getContentsMargins()
        content.setContentsMargins(
            content_margins[0],
            0,
            content_margins[2],
            content_margins[3],
        )
        content.setSpacing(10)

        settings_group, settings_heading = create_section_group(
            self.tr("Frame and image output"),
            self,
        )
        settings_group.setMinimumWidth(320)
        settings_layout = QVBoxLayout(settings_group)
        settings_layout.setSpacing(4)
        form = QFormLayout()
        settings_heading_row = QWidget(settings_group)
        settings_heading_layout = QHBoxLayout(settings_heading_row)
        settings_heading_layout.setContentsMargins(0, 0, 0, 0)
        settings_heading_layout.setSpacing(6)
        settings_heading_layout.addWidget(settings_heading, 1)
        self._exclusion_syntax_help = InteractionHelpButton(
            interaction_help,
            self.tr("Frame and image output help"),
            settings_heading_row,
            entry_ids=(
                "mix-browser.shp-frame-exclusion-syntax",
                "mix-browser.shp-frame-number-width-edit",
            ),
            size=22,
        )
        settings_heading_layout.addWidget(
            self._exclusion_syntax_help,
            0,
            Qt.AlignmentFlag.AlignRight,
        )
        form.addRow(settings_heading_row)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setVerticalSpacing(4)

        self._frame_start = QSpinBox(settings_group)
        self._frame_start.setRange(1, max(1, self._frame_count))
        self._frame_start.setValue(1)
        start_row = QWidget(settings_group)
        start_layout = QHBoxLayout(start_row)
        start_layout.setContentsMargins(0, 0, 0, 0)
        start_layout.setSpacing(6)
        start_layout.addWidget(self._frame_start, 1)
        self._minimum_button = ApplicationPushButton(
            self.tr("Minimum"),
            start_row,
        )
        self._minimum_button.clicked.connect(
            lambda: self._frame_start.setValue(self._frame_start.minimum())
        )
        start_layout.addWidget(self._minimum_button)
        form.addRow(self.tr("First frame"), start_row)

        self._frame_end = QSpinBox(settings_group)
        self._frame_end.setRange(1, max(1, self._frame_count))
        self._frame_end.setValue(max(1, self._frame_count))
        end_row = QWidget(settings_group)
        end_layout = QHBoxLayout(end_row)
        end_layout.setContentsMargins(0, 0, 0, 0)
        end_layout.setSpacing(6)
        end_layout.addWidget(self._frame_end, 1)
        self._maximum_button = ApplicationPushButton(
            self.tr("Maximum"),
            end_row,
        )
        self._maximum_button.clicked.connect(
            lambda: self._frame_end.setValue(self._frame_end.maximum())
        )
        frame_bound_button_width = max(
            self._minimum_button.sizeHint().width(),
            self._maximum_button.sizeHint().width(),
        )
        self._minimum_button.setFixedWidth(frame_bound_button_width)
        self._maximum_button.setFixedWidth(frame_bound_button_width)
        end_layout.addWidget(self._maximum_button)
        form.addRow(self.tr("Last frame"), end_row)

        self._excluded_frames = QLineEdit(settings_group)
        self._excluded_frames.setPlaceholderText(self.tr("For example: 3, 7-9"))
        exclusion_row = QWidget(settings_group)
        exclusion_layout = QHBoxLayout(exclusion_row)
        exclusion_layout.setContentsMargins(0, 0, 0, 0)
        exclusion_layout.setSpacing(6)
        exclusion_layout.addWidget(self._excluded_frames, 1)
        form.addRow(self.tr("Exclude frames"), exclusion_row)

        self._image_format = RoundedComboBox(settings_group)
        self._image_format.addItem(self.tr("PNG"), "png")
        self._image_format.addItem(self.tr("BMP"), "bmp")
        self._image_format.addItem(self.tr("JPEG / JPG"), "jpg")
        self._image_format.addItem(self.tr("WebP"), "webp")
        self._image_format.addItem(self.tr("GIF"), "gif")
        self._image_format.addItem(self.tr("TIFF / TIF"), "tif")
        self._image_format.setCurrentIndex(
            max(0, self._image_format.findData(self._preferences["image_format"]))
        )
        format_row = QWidget(settings_group)
        format_layout = QHBoxLayout(format_row)
        format_layout.setContentsMargins(0, 0, 0, 0)
        format_layout.setSpacing(6)
        format_layout.addWidget(self._image_format, 1)
        self._format_options_button = ApplicationPushButton(
            self.tr("Format options..."),
            format_row,
        )
        self._format_options_button.setMinimumWidth(
            self._format_options_button.sizeHint().width()
        )
        self._format_options_button.setToolTip(
            self.tr(
                "Set quality, compression, palette, or animation timing for this format."
            )
        )
        self._format_options_button.clicked.connect(self._open_format_options)
        format_layout.addWidget(self._format_options_button)
        form.addRow(self.tr("Image format"), format_row)
        self._format_state_label = QLabel(settings_group)
        self._format_description = QLabel(settings_group)
        self._format_description.setWordWrap(True)
        form.addRow("", self._format_state_label)
        form.addRow("", self._format_description)

        self._destination = QLineEdit(settings_group)
        self._destination.setPlaceholderText(
            self.tr("Leave blank to use: {0}").format(
                _relative_directory_hint(
                    str(self._preferences["output_directory"])
                )
            )
        )
        self._destination.setToolTip(self._destination.placeholderText())
        browse_row = QHBoxLayout()
        browse_row.setContentsMargins(0, 0, 0, 0)
        browse_row.setSpacing(6)
        browse_row.addWidget(self._destination, 1)
        self._browse_button = ApplicationPushButton(
            self.tr("Browse..."),
            settings_group,
        )
        self._browse_button.clicked.connect(self._browse_for_destination)
        browse_row.addWidget(self._browse_button)
        form.addRow(self.tr("Output folder"), browse_row)

        self._create_subfolder = QCheckBox(
            self.tr("Create a subfolder named after the SHP file"),
            settings_group,
        )
        self._create_subfolder.setChecked(bool(self._preferences["create_subfolder"]))
        form.addRow("", self._create_subfolder)
        self._overwrite_existing = QCheckBox(
            self.tr("Overwrite existing output files"),
            settings_group,
        )
        self._overwrite_existing.setChecked(bool(self._preferences["overwrite"]))
        form.addRow("", self._overwrite_existing)

        self._filename_prefix = QLineEdit(settings_group)
        self._filename_prefix.setPlaceholderText(
            self.tr("Leave blank to use: {0}").format(
                Path(source_name.replace("\\", "/")).stem or "SHP"
            )
        )
        self._filename_prefix.setToolTip(
            self._filename_prefix.placeholderText()
        )
        form.addRow(self.tr("Filename prefix"), self._filename_prefix)

        self._separator = QLineEdit(settings_group)
        self._separator.setMaxLength(24)
        self._separator.setPlaceholderText(
            self.tr("Leave blank to use: {0}").format(
                self._preferences["separator"]
            )
        )
        self._separator.setToolTip(self._separator.placeholderText())
        form.addRow(self.tr("Frame-number separator"), self._separator)
        self._separator_label = form.labelForField(self._separator)

        self._numbering_button = ApplicationToolButton(settings_group)
        self._numbering_button.setAccessibleName(
            self.tr("Frame-number width options")
        )
        self._numbering_menu = RoundedMenu(parent=self._numbering_button)
        self._numbering_minimum_action = self._numbering_menu.addAction("")
        self._numbering_minimum_action.setCheckable(True)
        self._numbering_minimum_action.triggered.connect(
            lambda _checked=False: self._select_numbering_mode("minimum-four")
        )
        self._numbering_fit_action = self._numbering_menu.addAction(
            self.tr("Pad to the highest exported frame number")
        )
        self._numbering_fit_action.setCheckable(True)
        self._numbering_fit_action.triggered.connect(
            lambda _checked=False: self._select_numbering_mode("fit")
        )
        self._numbering_button.setMenu(self._numbering_menu)
        self._numbering_button.set_popup_text_candidates(
            (
                self.tr("At least {0} digits").format(
                    MAX_MINIMUM_FRAME_DIGITS
                ),
                self.tr("Pad to the highest exported frame number"),
            )
        )
        self._numbering_button.setPopupMode(
            ApplicationToolButton.ToolButtonPopupMode.InstantPopup
        )
        form.addRow(self.tr("Frame-number width"), self._numbering_button)
        self._numbering_label = form.labelForField(self._numbering_button)
        self._sync_numbering_controls()
        settings_layout.addLayout(form)

        settings_layout.addStretch(1)
        settings_group.setMinimumWidth(
            max(
                settings_group.minimumWidth(),
                settings_group.sizeHint().width(),
            )
            + _PREVIEW_COLUMN_WIDTH_GROWTH
        )
        content.addWidget(settings_group, 3)

        preview_group, preview_heading = create_section_group(
            self.tr("Preview"),
            self,
        )
        preview_group.setObjectName("ShpFrameExportPreviewGroup")
        preview_layout = QVBoxLayout(preview_group)
        preview_margins = preview_layout.contentsMargins()
        preview_layout.setContentsMargins(
            preview_margins.left(),
            preview_margins.top(),
            preview_margins.right(),
            0,
        )
        preview_layout.setSpacing(4)
        preview_heading.setFixedHeight(preview_heading.sizeHint().height())
        preview_layout.addWidget(preview_heading)
        self._impact_notice = QLabel(
            self.tr(
                "Blue text identifies controls that affect the final export result."
            ),
            preview_group,
        )
        self._impact_notice.setObjectName("shpExportImpactNotice")
        self._impact_notice.setWordWrap(True)
        preview_layout.addWidget(self._impact_notice)
        self._export_preview = EntryPreviewPane(
            preview_group,
            interaction_help=interaction_help,
            progress_controller=progress_controller,
            task_executor=task_executor,
        )
        self._export_preview.set_shp_segment_dropdown_wheel_disabled(
            settings.value(
                SHP_SEGMENTS_DISABLE_DROPDOWN_WHEEL_KEY,
                False,
                type=bool,
            )
        )
        self._export_preview.set_shp_segment_presets_exempt_from_multi_select(
            settings.value(
                SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
                True,
                type=bool,
            )
        )
        self._export_preview.shp_segment_dropdown_wheel_preference_changed.connect(
            self.shp_segment_dropdown_wheel_preference_changed.emit
        )
        self._export_preview.shp_segment_presets_multi_select_preference_changed.connect(
            self.shp_segment_presets_multi_select_preference_changed.emit
        )
        self._export_preview.setMinimumWidth(
            self._preview_width + _PREVIEW_COLUMN_WIDTH_GROWTH
        )
        self._export_preview.setFixedHeight(self._preview_height)
        self._export_preview.show_result(result, "utf-8")
        self._export_preview.set_preview_object_name(source_name)
        self._export_preview.set_preview_background(
            str(self._preview_preferences["background_mode"]),
            str(self._preview_preferences["background_color"]),
        )
        self._export_preview.set_shp_shadow_color(
            str(self._preview_preferences["shadow_color"])
        )
        self._export_preview.set_asset_boundaries_visible(
            bool(self._preview_preferences["asset_boundaries"])
        )
        self._export_preview.set_transparent_index_transparent(
            bool(self._preview_preferences["transparent_index"])
        )
        self._export_preview.set_palette_use_categories_enabled(
            bool(self._preview_preferences["palette_use_categories"])
        )
        self._export_preview.set_auto_play_preferences(
            shp_animations=bool(
                self._preview_preferences["auto_play_shp_animations"]
            ),
            hva_animations=False,
            audio=False,
            video=False,
        )
        self._export_preview.set_animation_playback_preferences(
            *self._animation_playback_preferences
        )
        self._export_preview.set_animation_loop_mode(
            self._animation_loop_mode
        )
        self._export_preview.set_animation_loop_enabled(
            self._animation_loop_enabled
        )
        self._export_preview.set_animation_fixed_interval_ms(
            self._animation_fixed_interval_ms
        )
        self._export_preview.set_exclude_empty_frames(
            bool(self._preview_preferences["exclude_empty_frames"])
        )
        self._export_preview.shp_empty_frame_filter_changed.connect(
            self._save_exclude_empty_frames_preference
        )
        self._export_preview.configure_for_shp_frame_export()
        self._export_preview.set_popup_bounds_widget(preview_group)
        stable_preview_content_width = max(
            self._preview_width + _PREVIEW_COLUMN_WIDTH_GROWTH,
            self._export_preview.minimumWidth(),
        )
        self._export_preview.setMinimumWidth(stable_preview_content_width)
        self._export_preview.game_config_version_changed.connect(
            self.game_config_version_changed.emit
        )
        self._export_preview.shp_export_state_changed.connect(
            self._refresh_export_preview_state
        )
        self._export_preview.shp_shadow_merge_changing.connect(
            self._prepare_shadow_merge_filter
        )
        self._export_preview.background_preference_changed.connect(
            self._save_preview_background_preference
        )
        self._export_preview.shp_shadow_color_preference_changed.connect(
            self._save_preview_shadow_color_preference
        )
        self._export_preview.boundary_visibility_preference_changed.connect(
            lambda enabled: self._settings.set_preference(
                _PREVIEW_PREFERENCE_PREFIX + "showAssetBoundaries",
                bool(enabled),
            )
        )
        self._export_preview.transparent_index_preference_changed.connect(
            lambda enabled: self._settings.set_preference(
                _PREVIEW_PREFERENCE_PREFIX + "transparentIndexIsTransparent",
                bool(enabled),
            )
        )
        self._export_preview.palette_use_categories_preference_changed.connect(
            lambda enabled: self._settings.set_preference(
                _PREVIEW_PREFERENCE_PREFIX + "paletteUseCategories",
                bool(enabled),
            )
        )
        self._export_preview.auto_play_preference_changed.connect(
            self._save_preview_auto_play_preference
        )
        self._export_preview.animation_playback_preference_changed.connect(
            self._save_animation_playback_preference
        )
        self._export_preview.animation_loop_mode_preference_changed.connect(
            self._save_animation_loop_mode_preference
        )
        self._export_preview.animation_loop_enabled_changed.connect(
            self._save_animation_loop_enabled_preference
        )
        self._export_preview.animation_sequence_mode_changed.connect(
            self._update_format_info
        )
        self._export_preview.animation_fixed_interval_preference_changed.connect(
            self._save_animation_fixed_interval_preference
        )
        preview_layout.addWidget(self._export_preview, 1)
        preview_group.setMinimumWidth(
            max(
                preview_group.minimumWidth(),
                preview_group.minimumSizeHint().width(),
            )
        )

        frames_group, frames_heading = create_section_group(
            self.tr("Filtered frames"),
            self,
        )
        frames_group.setMinimumWidth(320 + _PREVIEW_COLUMN_WIDTH_GROWTH)
        frames_layout = QVBoxLayout(frames_group)
        frames_heading_row = QWidget(frames_group)
        frames_heading_layout = QHBoxLayout(frames_heading_row)
        frames_heading_layout.setContentsMargins(0, 0, 0, 0)
        frames_heading_layout.setSpacing(6)
        frames_heading_layout.addWidget(frames_heading, 1)
        self._frame_preview_help = InteractionHelpButton(
            interaction_help,
            self.tr("Frame preview help"),
            frames_heading_row,
            entry_ids=(
                "mix-browser.shp-frame-preview-multi-select",
                "mix-browser.shp-frame-preview-context-menu",
            ),
            size=22,
        )
        frames_heading_layout.addWidget(
            self._frame_preview_help,
            0,
            Qt.AlignmentFlag.AlignRight,
        )
        frames_layout.addWidget(frames_heading_row)
        self._preview_empty = QLabel(
            self.tr("No frames are available to preview with the current filters."),
            frames_group,
        )
        self._preview_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview_empty.setWordWrap(True)
        self._preview_empty.setMinimumWidth(0)
        self._preview_empty.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Expanding,
        )
        frames_layout.addWidget(self._preview_empty, 1)
        self._preview_view = _TwoColumnFramePreviewView(frames_group)
        self._preview_view.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self._preview_view.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self._preview_view.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectItems
        )
        self._preview_view.setWordWrap(False)
        self._preview_view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._preview_view.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self._preview_view.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self._preview_view.customContextMenuRequested.connect(
            self._show_preview_context_menu
        )
        self._preview_model = _FramePreviewModel(self._preview_view)
        self._preview_view.setModel(self._preview_model)
        self._preview_view.selectionModel().currentChanged.connect(
            self._on_filtered_frame_current_changed
        )
        self._preview_model.modelReset.connect(
            self._preview_view.schedule_grid_size_update
        )
        self._preview_view.setItemDelegate(
            _FramePreviewDelegate(self._preview_view)
        )
        self._export_preview.shp_frame_changed.connect(
            self._on_export_preview_frame_changed
        )
        self._export_preview.shp_segment_export_filter_requested.connect(
            self._replace_frame_filter_from_segments
        )
        install_shape_aware_scrollbars(self._preview_view)
        frames_layout.addWidget(self._preview_view, 1)
        content.addWidget(preview_group)
        content.addWidget(frames_group, 3)
        layout.addLayout(content, 1)

        self._buttons = ApplicationDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Ok,
            Qt.Orientation.Horizontal,
            self,
        )
        cancel_button = self._buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_button is not None:
            cancel_button.setText(self.tr("Close"))
        self._export_button = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        if self._export_button is not None:
            self._export_button.setText(self.tr("Export"))
        self._buttons.accepted.connect(self._request_export)
        self._buttons.rejected.connect(self.reject)
        footer = QWidget(self)
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(8)
        self._result_label = InlineMessageFrame(footer)
        self._base_result_message = ""
        self._base_result_kind = "info"
        self._preview_hover_status = ""
        self._export_preview.hover_status_changed.connect(
            self._on_preview_hover_status_changed
        )
        footer_layout.addWidget(self._result_label, 1)
        footer_layout.addWidget(self._buttons)
        layout.addWidget(footer)
        minimum_content_width = max(
            self.minimumWidth(),
            self.minimumSizeHint().width(),
        )
        minimum_content_height = max(
            target_height,
            self.sizeHint().height(),
        )
        self.setMinimumWidth(minimum_content_width)
        self.setMinimumHeight(minimum_content_height)
        self.resize(
            max(self.width(), minimum_content_width),
            minimum_content_height,
        )

        for widget in (
            self._frame_start,
            self._frame_end,
            self._destination,
            self._filename_prefix,
            self._separator,
        ):
            if isinstance(widget, QSpinBox):
                widget.valueChanged.connect(self._refresh_selection)
            else:
                widget.textChanged.connect(self._refresh_selection)
        self._excluded_frames.textChanged.connect(
            self._on_excluded_frames_text_changed
        )
        self._excluded_frames.editingFinished.connect(
            self._sync_excluded_frames_field
        )
        self._frame_start.valueChanged.connect(self._sync_frame_bound_buttons)
        self._frame_end.valueChanged.connect(self._sync_frame_bound_buttons)
        self._frame_start.valueChanged.connect(self._sync_excluded_frames_field)
        self._frame_end.valueChanged.connect(self._sync_excluded_frames_field)
        self._image_format.currentIndexChanged.connect(self._refresh_selection)
        self._image_format.currentIndexChanged.connect(self._update_format_info)
        self._create_subfolder.toggled.connect(self._refresh_selection)
        self._overwrite_existing.toggled.connect(self._refresh_selection)
        self.finished.connect(self._save_preferences)
        self.finished.connect(self._shutdown_export_preview)

        self._update_format_info()
        self._refresh_export_preview_state()
        self._sync_excluded_frames_field()
        self._refresh_selection()
        self._sync_frame_bound_buttons()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self._finish_initial_preview_layout)

    def _shutdown_export_preview(self, *_args) -> None:
        self._export_preview.shutdown()

    def _finish_initial_preview_layout(self) -> None:
        if self._initial_preview_positioned:
            return
        self._initial_preview_positioned = True
        if self.layout() is not None:
            self.layout().activate()
        if self._export_preview.layout() is not None:
            self._export_preview.layout().activate()
        self._export_preview.reset_image_zoom()

    def _sync_frame_bound_buttons(self, *_args) -> None:
        self._minimum_button.setEnabled(
            self._frame_start.value() != self._frame_start.minimum()
        )
        self._maximum_button.setEnabled(
            self._frame_end.value() != self._frame_end.maximum()
        )

    def _sync_numbering_controls(self) -> None:
        uses_minimum_width = self._numbering_mode == "minimum-four"
        if uses_minimum_width:
            minimum_label = self.tr(
                "At least {0} digits; expand when needed (click to edit)"
            ).format(self._minimum_frame_digits)
        else:
            minimum_label = self.tr(
                "At least {0} digits; expand when needed"
            ).format(self._minimum_frame_digits)
        self._numbering_minimum_action.setText(minimum_label)
        self._numbering_minimum_action.setChecked(uses_minimum_width)
        self._numbering_fit_action.setChecked(not uses_minimum_width)
        self._numbering_button.setText(
            self.tr("At least {0} digits").format(self._minimum_frame_digits)
            if uses_minimum_width
            else self.tr("Pad to the highest exported frame number")
        )

    def _select_numbering_mode(self, mode: str) -> None:
        if mode == self._numbering_mode:
            if mode == "minimum-four":
                self._prompt_custom_minimum_frame_digits()
            else:
                self._sync_numbering_controls()
            return
        self._numbering_mode = mode
        self._sync_numbering_controls()
        self._refresh_selection()

    def _prompt_custom_minimum_frame_digits(self) -> None:
        dialog = ApplicationDialog(self)
        dialog.setWindowTitle(self.tr("Minimum frame-number width"))
        dialog.setMinimumWidth(340)
        label = QLabel(
            self.tr(
                "Set the minimum number of digits used in frame filenames. "
                "Numbers expand beyond this width when needed."
            ),
            dialog,
        )
        label.setWordWrap(True)
        digits_input = QSpinBox(dialog)
        digits_input.setRange(1, MAX_MINIMUM_FRAME_DIGITS)
        digits_input.setValue(self._minimum_frame_digits)
        buttons = ApplicationDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            Qt.Orientation.Horizontal,
            dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label)
        layout.addWidget(digits_input)
        button_row = QHBoxLayout()
        reset_button = ApplicationPushButton(
            self.tr("Reset", "Reset the minimum frame-number width"),
            dialog,
        )
        reset_button.setEnabled(
            digits_input.value() != DEFAULT_MINIMUM_FRAME_DIGITS
        )
        digits_input.valueChanged.connect(
            lambda value: reset_button.setEnabled(
                value != DEFAULT_MINIMUM_FRAME_DIGITS
            )
        )
        reset_button.clicked.connect(
            lambda _checked=False: digits_input.setValue(
                DEFAULT_MINIMUM_FRAME_DIGITS
            )
        )
        button_row.addWidget(reset_button)
        button_row.addStretch(1)
        button_row.addWidget(buttons)
        layout.addLayout(button_row)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._minimum_frame_digits = digits_input.value()
            self._refresh_selection()
        self._sync_numbering_controls()

    def _save_preview_background_preference(
        self,
        mode: str,
        custom_color: str,
    ) -> None:
        color = QColor(custom_color)
        if not color.isValid():
            return
        normalized_color = color.name(QColor.NameFormat.HexRgb)
        self._settings.set_preference(
            _PREVIEW_PREFERENCE_PREFIX + "background/mode",
            mode,
        )
        self._settings.set_preference(
            PREVIEW_BACKGROUND_CUSTOM_COLOR_KEY,
            normalized_color,
        )
        if mode == "custom":
            self.preview_background_custom_color_changed.emit(normalized_color)

    def _save_preview_shadow_color_preference(self, color: str) -> None:
        normalized = normalize_shp_shadow_color(color)
        if normalized is None:
            return
        self._preview_preferences["shadow_color"] = normalized
        self._settings.set_preference(
            _PREVIEW_PREFERENCE_PREFIX + "shpShadowColor",
            normalized,
        )

    def _save_exclude_empty_frames_preference(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self._preview_preferences["exclude_empty_frames"] = enabled
        self._settings.set_preference(
            _PREVIEW_PREFERENCE_PREFIX + "excludeEmptyFrames",
            enabled,
        )
        self._sync_excluded_frames_field()
        self._refresh_selection()

    def _save_preview_auto_play_preference(
        self,
        preference: str,
        enabled: bool,
    ) -> None:
        if preference != "shp_animations":
            return
        self._settings.set_preference(
            _PREVIEW_PREFERENCE_PREFIX + "autoPlay/shp_animations",
            bool(enabled),
        )

    def _save_animation_playback_preference(
        self,
        mode: str,
        game_mode: str,
        speed_level: int,
        custom_speed_fps: int,
    ) -> None:
        self._animation_playback_preferences = normalize_animation_playback_preferences(
            mode,
            game_mode,
            speed_level,
            custom_speed_fps,
        )
        self.animation_playback_preference_changed.emit(
            *self._animation_playback_preferences
        )
        self._update_format_info()

    def _save_animation_loop_mode_preference(self, mode: str) -> None:
        self._animation_loop_mode = normalize_animation_loop_mode(mode)
        self._settings.set_preference(
            "preview/animationPlayback/loopMode",
            self._animation_loop_mode,
        )
        self.animation_loop_mode_preference_changed.emit(
            self._animation_loop_mode
        )
        self._update_format_info()

    def _save_animation_loop_enabled_preference(self, enabled: bool) -> None:
        self._animation_loop_enabled = bool(enabled)
        self._settings.set_preference(
            "preview/animationPlayback/loopEnabled",
            self._animation_loop_enabled,
        )
        self.animation_loop_enabled_preference_changed.emit(
            self._animation_loop_enabled
        )
        self._update_format_info()

    def _animation_output_loops_indefinitely(self) -> bool:
        return self._export_preview.shp_animation_loop_enabled()

    def _animation_loop_mode_supported_for_current_export(self) -> bool:
        image_format = str(self._image_format.currentData()).casefold()
        return image_format not in {"gif", "webp"}

    def _save_animation_fixed_interval_preference(
        self,
        duration_ms: int,
    ) -> None:
        self._animation_fixed_interval_ms = min(
            max(int(duration_ms), 1),
            MAX_ANIMATION_FIXED_INTERVAL_MS,
        )
        self._settings.set_preference(
            "preview/animationPlayback/fixedIntervalMs",
            self._animation_fixed_interval_ms,
        )
        self.animation_fixed_interval_preference_changed.emit(
            self._animation_fixed_interval_ms
        )
        self._update_format_info()
        self._refresh_selection()

    def set_animation_playback_preferences(
        self,
        mode: str,
        game_mode: str,
        speed_level: int,
        custom_speed_fps: int,
    ) -> None:
        self._animation_playback_preferences = normalize_animation_playback_preferences(
            mode,
            game_mode,
            speed_level,
            custom_speed_fps,
        )
        self._export_preview.set_animation_playback_preferences(
            *self._animation_playback_preferences
        )
        self._update_format_info()
        self._refresh_selection()

    def set_animation_fixed_interval_ms(self, duration_ms: int) -> None:
        self._animation_fixed_interval_ms = min(
            max(int(duration_ms), 1),
            MAX_ANIMATION_FIXED_INTERVAL_MS,
        )
        self._export_preview.set_animation_fixed_interval_ms(
            self._animation_fixed_interval_ms
        )
        self._update_format_info()
        self._refresh_selection()

    def set_animation_loop_mode(self, mode: str) -> None:
        self._animation_loop_mode = normalize_animation_loop_mode(mode)
        self._export_preview.set_animation_loop_mode(self._animation_loop_mode)

    def set_animation_loop_enabled(self, enabled: bool) -> None:
        self._animation_loop_enabled = bool(enabled)
        self._export_preview.set_animation_loop_enabled(
            self._animation_loop_enabled
        )

    def set_animation_auto_loop(self, enabled: bool) -> None:
        """Compatibility adapter for callers using the former boolean API."""
        self.set_animation_loop_enabled(enabled)

    def set_shp_segment_dropdown_wheel_disabled(
        self,
        disabled: bool,
    ) -> None:
        self._export_preview.set_shp_segment_dropdown_wheel_disabled(disabled)

    def set_shp_segment_presets_exempt_from_multi_select(
        self,
        enabled: bool,
    ) -> None:
        self._export_preview.set_shp_segment_presets_exempt_from_multi_select(
            enabled
        )

    @property
    def preview_result(self) -> EntryPreviewResult | None:
        snapshot = self._snapshot
        return snapshot[1] if snapshot is not None else None

    def update_game_config_result(
        self,
        expected_result: EntryPreviewResult,
        result: EntryPreviewResult,
    ) -> bool:
        if (
            self.preview_result is not expected_result
            or self._export_preview.current_result is not expected_result
        ):
            return False
        if not self._export_preview.update_palette_sources(result):
            return False
        self._refresh_export_preview_state()
        self._update_format_info()
        return True

    def restore_game_config_result(
        self,
        expected_result: EntryPreviewResult,
        *,
        show_failure: bool = False,
    ) -> bool:
        if self.preview_result is not expected_result:
            return False
        if not self._export_preview.restore_game_config_version(expected_result):
            return False
        if show_failure:
            self._export_preview.show_palette_lookup_failure()
        self._update_format_info()
        return True

    def _animation_frame_duration_for_format(self, image_format: str) -> int:
        duration_ms = self._export_preview.animation_fixed_interval_ms()
        duration_ms = min(
            max(duration_ms, 1),
            MAX_ANIMATION_FIXED_INTERVAL_MS,
        )
        if image_format == "gif":
            duration_ms = min(
                MAX_ANIMATION_FIXED_INTERVAL_MS,
                max(10, ((duration_ms + 5) // 10) * 10),
            )
        return duration_ms

    def _prepare_shadow_merge_filter(self, enabled: bool) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            return
        result = snapshot[1]
        total_frame_count = len(result.frames)
        if total_frame_count < 2 or total_frame_count % 2:
            return
        half_frame_count = total_frame_count // 2
        selected_frames = set(self._selected_frame_numbers)
        if enabled:
            mapped_frames = tuple(
                frame_number
                for frame_number in range(1, half_frame_count + 1)
                if frame_number in selected_frames
                and frame_number + half_frame_count in selected_frames
            )
            self._replace_frame_filter(mapped_frames, half_frame_count)
            return

        original_frames = tuple(
            frame_number
            for merged_frame in sorted(selected_frames)
            for frame_number in (
                merged_frame,
                merged_frame + half_frame_count,
            )
        )
        self._replace_frame_filter(original_frames, total_frame_count)

    def _replace_frame_filter(
        self,
        frame_numbers: tuple[int, ...],
        frame_count: int,
    ) -> None:
        if frame_numbers:
            frame_start = min(frame_numbers)
            frame_end = max(frame_numbers)
            excluded = set(range(frame_start, frame_end + 1)) - set(
                frame_numbers
            )
        else:
            frame_start = 1
            frame_end = max(1, frame_count)
            excluded = set(range(frame_start, frame_end + 1))
        if self._export_preview.exclude_empty_frames():
            excluded.difference_update(
                self._export_preview.empty_shp_export_frame_numbers()
            )
        self._manual_excluded_frame_numbers = excluded

        self._suppress_filter_refresh = True
        maximum = max(1, frame_count)
        self._frame_start.setRange(1, maximum)
        self._frame_end.setRange(1, maximum)
        self._frame_start.setValue(frame_start)
        self._frame_end.setValue(frame_end)
        self._sync_frame_bound_buttons()
        self._suppress_filter_refresh = False
        self._sync_excluded_frames_field()

    def _on_excluded_frames_text_changed(self, text: str) -> None:
        if self._syncing_excluded_frames_field:
            return
        try:
            maximum = self._frame_count
            frame_numbers = {
                frame_number
                for start, end in parse_frame_exclusion_ranges(text)
                for frame_number in range(
                    max(1, start),
                    min(maximum, end) + 1,
                )
                if max(1, start) <= min(maximum, end)
            }
        except ValueError:
            self._refresh_selection()
            return
        if self._export_preview.exclude_empty_frames():
            frame_numbers.difference_update(
                self._export_preview.empty_shp_export_frame_numbers()
            )
        self._manual_excluded_frame_numbers = frame_numbers
        self._refresh_selection()

    def _sync_excluded_frames_field(self) -> None:
        frame_numbers = set(self._manual_excluded_frame_numbers)
        if self._export_preview.exclude_empty_frames():
            range_start = self._frame_start.value()
            range_end = self._frame_end.value()
            frame_numbers.update(
                frame_number
                for frame_number in self._export_preview.empty_shp_export_frame_numbers()
                if range_start <= frame_number <= range_end
            )
        maximum = max(1, self._frame_count)
        frame_numbers = {
            frame_number
            for frame_number in frame_numbers
            if 1 <= frame_number <= maximum
        }
        text = self._format_frame_ranges(frame_numbers)
        if self._excluded_frames.text() == text:
            return
        self._syncing_excluded_frames_field = True
        was_blocked = self._excluded_frames.blockSignals(True)
        self._excluded_frames.setText(text)
        self._excluded_frames.blockSignals(was_blocked)
        self._syncing_excluded_frames_field = False

    def _replace_frame_filter_from_segments(
        self,
        frame_numbers: tuple[int, ...],
    ) -> None:
        self._replace_frame_filter(frame_numbers, self._frame_count)
        self._refresh_selection()

    @staticmethod
    def _format_frame_ranges(frame_numbers: set[int]) -> str:
        ranges: list[tuple[int, int]] = []
        for frame_number in sorted(frame_numbers):
            if ranges and frame_number == ranges[-1][1] + 1:
                ranges[-1] = (ranges[-1][0], frame_number)
            else:
                ranges.append((frame_number, frame_number))
        return ";".join(
            str(start) if start == end else f"{start}-{end}"
            for start, end in ranges
        )

    def _refresh_export_preview_state(self, *_args) -> None:
        preview_state = self._export_preview.shp_export_snapshot()
        if preview_state is None:
            self._snapshot = None
            self._frame_count = 0
        else:
            result, palette_index, transparent_index, combine_shadow_frames = (
                preview_state
            )
            self._snapshot = (
                self._source_name,
                result,
                palette_index,
                transparent_index,
                combine_shadow_frames,
            )
            self._frame_count = shp_frame_count_for_export(
                result,
                combine_shadow_frames=combine_shadow_frames,
            )
        maximum = max(1, self._frame_count)
        self._frame_start.setMaximum(maximum)
        self._frame_end.setMaximum(maximum)
        self._sync_frame_bound_buttons()
        self._sync_excluded_frames_field()
        self._refresh_selection()

    def export_context(self) -> tuple[str, EntryPreviewResult, int] | None:
        snapshot = self._snapshot
        if snapshot is None:
            return None
        source_name, result, palette_index, _transparent_index, _combine = snapshot
        return source_name, result, palette_index

    def export_options(self) -> ShpFrameExportOptions:
        options = self._build_options()
        self._validate_options(options)
        return options

    def _update_format_info(self, *_args) -> None:
        image_format = str(self._image_format.currentData())
        animation_loops = self._animation_output_loops_indefinitely()
        playback_mode, _game_mode, _speed_level, _custom_speed_fps = (
            self._export_preview.animation_playback_preferences()
        )
        timing_mode = (
            ANIMATION_EXPORT_FIXED_DURATION
            if playback_mode == ANIMATION_PLAYBACK_FIXED
            else ANIMATION_EXPORT_RA2_YR
        )
        has_format_options = image_format != "bmp"
        self._format_options_button.setEnabled(has_format_options)
        self._format_options_button.setToolTip(
            self.tr(
                "Set image quality, compression, color count, or output extension for this format."
            )
            if has_format_options
            else self.tr("This format has no additional encoding parameters.")
        )
        combines_frames = image_format in MULTI_FRAME_SHP_FRAME_IMAGE_FORMATS
        result = self._snapshot[1] if self._snapshot is not None else None
        self._export_preview.set_shp_export_output_impact_context(
            transparent_index_affects_output=(
                image_format.casefold()
                in TRANSPARENT_SHP_FRAME_IMAGE_FORMATS
            ),
            animation_sequence_affects_output=(
                image_format.casefold() in {"gif", "webp"}
            ),
            animation_loop_affects_output=(
                image_format.casefold() in {"gif", "webp"}
            ),
            animation_loop_mode_affects_output=(
                False
            ),
            animation_loop_mode_supported=(
                self._animation_loop_mode_supported_for_current_export()
            ),
            animation_timing_affects_output=(
                image_format.casefold() in {"gif", "webp"}
            ),
            game_config_version_affects_output=(
                image_format.casefold() in {"gif", "webp"}
                and timing_mode == ANIMATION_EXPORT_RA2_YR
            ),
        )
        animation_frame_duration_ms = (
            self._animation_frame_duration_for_format(image_format)
        )
        effective_export_rate = None
        if timing_mode == ANIMATION_EXPORT_RA2_YR:
            _playback_mode, game_mode, speed_level, custom_speed_fps = (
                self._export_preview.animation_playback_preferences()
            )
            base_rate = animation_playback_rate(
                game_mode,
                speed_level,
                custom_speed_fps,
            )
            playback_speed_level = speed_level
            playback_rate = base_rate
            sequence_selections = shp_frame_segment_timing_selections(
                result.shp_frame_segments if result is not None else (),
                self._export_preview.shp_segment_selections(),
            )
            selected_timing_sources = tuple(
                source
                for selection in sequence_selections
                for source in (selection.opening or selection.segment,)
                if source.frame_delay_ticks is not None or source.timing_kind
            )
            has_unresolved_timing = any(
                source.frame_delay_ticks is None
                for source in selected_timing_sources
            )
            sequence_timings = {
                (source.frame_delay_ticks, source.frame_delay_normalized)
                for source in selected_timing_sources
                if source.frame_delay_ticks is not None
            }
            has_static_timing = any(
                frame_delay == 0
                for frame_delay, _normalized in sequence_timings
            )
            cycle_plan = self._export_preview.current_shp_game_cycle_plan()
            if cycle_plan is not None:
                if cycle_plan.fallback_to_container_order:
                    effective_export_rate = Fraction(base_rate, 1)
                    animation_timing = self.tr(
                        "~{0} FPS by SHP-order fallback"
                    ).format(f"{float(effective_export_rate):.2f}")
                else:
                    cycle_ticks = sum(
                        cycle_plan.frame_duration_ticks,
                        Fraction(0, 1),
                    )
                    effective_export_rate = (
                        Fraction(
                            base_rate * len(cycle_plan.frame_numbers),
                            1,
                        )
                        / cycle_ticks
                    )
                    animation_timing = self.tr(
                        "{0} FPS by game action cycle"
                    ).format(f"{float(effective_export_rate):.2f}")
                    if cycle_plan.warning_kind:
                        animation_timing += self.tr(
                            "; some facings are skipped"
                        )
            elif has_static_timing:
                effective_export_rate = Fraction(base_rate, 1)
                animation_timing = self.tr(
                    "~{0} FPS by SHP-order fallback"
                ).format(f"{float(effective_export_rate):.2f}")
            elif has_unresolved_timing:
                animation_timing = self.tr(
                    "Per-frame SHP timing rules; unresolved timings use game-speed fallback"
                )
            elif len(sequence_timings) == 1:
                frame_delay, normalized = next(iter(sequence_timings))
                if frame_delay > 0:
                    effective_export_rate = effective_frame_delay_playback_rate(
                        playback_rate,
                        frame_delay,
                        normalized,
                        playback_speed_level,
                    )
                    animation_timing = self.tr(
                        "{0} FPS by selected SHP timing rule"
                    ).format(f"{float(effective_export_rate):.2f}")
                    if normalized:
                        animation_timing += self.tr("; Normalized rate")
                else:
                    effective_export_rate = Fraction(base_rate, 1)
                    animation_timing = self.tr(
                        "~{0} FPS by SHP-order fallback"
                    ).format(f"{float(effective_export_rate):.2f}")
            elif sequence_timings:
                animation_timing = self.tr(
                    "Per-frame SHP timing rules"
                )
            elif result is not None and result.animation_timing_context:
                effective_export_rate = base_rate
                animation_timing = self.tr(
                    "~{0} FPS by game-speed fallback"
                ).format(f"{float(effective_export_rate):.2f}")
            elif (
                result is not None
                and result.animation_timing is not None
                and result.animation_timing.rate is not None
                and result.animation_timing.rate < 0
            ):
                effective_export_rate = base_rate
                animation_timing = self.tr(
                    "~{0} FPS by game-speed fallback"
                ).format(f"{float(effective_export_rate):.2f}")
            else:
                effective_export_rate = effective_animation_frame_rate(
                    playback_rate
                    if result is not None
                    and result.animation_timing is not None
                    else base_rate,
                    result.animation_timing if result is not None else None,
                    playback_speed_level,
                )
                timing_rules = (
                    result.animation_timing if result is not None else None
                )
                if (
                    timing_rules is not None
                    and timing_rules.representative_rate is None
                ):
                    animation_timing = self.tr(
                        "~{0} FPS by game-speed fallback"
                    ).format(base_rate)
                else:
                    animation_timing = (
                        self.tr("Stopped by Rate rule")
                        if effective_export_rate is None
                        else self.tr("{0} FPS by RA2/YR rules").format(
                            f"{float(effective_export_rate):.2f}"
                        )
                    )
            if (
                cycle_plan is None
                and not sequence_timings
                and not has_unresolved_timing
                and result is not None
                and result.animation_timing is not None
            ):
                timing_rules = result.animation_timing
                if timing_rules.normalized:
                    animation_timing += self.tr("; Normalized rate")
                if timing_rules.random_rate:
                    animation_timing += self.tr(
                        "; RandomRate variation is not reproduced"
                    )
        else:
            animation_timing = self.tr("{0} ms per frame").format(
                animation_frame_duration_ms
            )
        self._separator.setEnabled(not combines_frames)
        self._numbering_button.setEnabled(not combines_frames)
        self._separator_label.setEnabled(not combines_frames)
        self._numbering_label.setEnabled(not combines_frames)
        descriptions = {
            "png": self.tr(
                "Lossless with transparency. Compression changes file size and speed, not image quality. Each selected frame is saved as a separate image file."
            ),
            "bmp": self.tr(
                "Uncompressed and opaque. Files are usually larger than compressed formats. Each selected frame is saved as a separate image file."
            ),
            "jpg": self.tr(
                "Lossy and opaque. Quality trades file size for detail; transparent pixels use their palette color. Each selected frame is saved as a separate image file."
            ),
            "webp": self.tr(
                "Lossy with transparency. Quality trades file size for detail. Selected frames are combined into one WebP animation at {0}, {1}."
            ).format(
                animation_timing,
                self.tr("looping indefinitely")
                if animation_loops
                else self.tr("playing once"),
            ),
        }
        self._format_description.setText(descriptions.get(image_format, ""))
        if image_format == "tif":
            compression_labels = {
                0: self.tr("None"),
                1: self.tr("LZW (lossless)"),
                2: self.tr("PackBits RLE (lossless)"),
            }
            self._format_description.setText(
                self.tr(
                    "TIFF uses {0} compression and preserves transparency. Selected frames are stored as pages in one TIFF file."
                ).format(
                    compression_labels[self._format_settings["tiff_compression"]]
                )
            )
        if image_format == "gif":
            self._format_description.setText(
                self.tr(
                    "Palette-based with up to {0} colors and binary transparency. Selected frames are combined into one GIF animation at {1}, {2}."
                ).format(
                    self._format_settings["gif_colors"],
                    animation_timing,
                    self.tr("looping indefinitely")
                    if animation_loops
                    else self.tr("playing once"),
                )
            )
        if image_format == "webp":
            short_delay = (
                animation_frame_duration_ms < 10
                if timing_mode == ANIMATION_EXPORT_FIXED_DURATION
                else effective_export_rate is not None
                and float(effective_export_rate) >= 100
            )
            if short_delay:
                self._format_description.setText(
                    self._format_description.text()
                    + " "
                    + self.tr(
                        "Very short frame delays may be rounded by some WebP viewers."
                    )
                )
        is_default = self._format_settings == SHP_FRAME_EXPORT_FORMAT_DEFAULTS
        self._format_state_label.setText(
            self.tr("Format settings: All defaults")
            if is_default
            else self.tr("Format settings: Custom")
        )
        self._format_state_label.setToolTip(
            self.tr("Format options are saved as user preferences.")
        )

    def _open_format_options(self) -> None:
        image_format = str(self._image_format.currentData())
        dialog = ApplicationDialog(self)
        dialog.setWindowTitle(
            self.tr("{0} options").format(
                self._image_format.currentText().split(" (")[0]
            )
        )
        dialog.setModal(True)
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        controls: dict[str, QCheckBox | QSpinBox | RoundedComboBox] = {}
        values = dict(self._format_settings)

        def add_option(
            key: str,
            label: str,
            minimum: int,
            maximum: int,
            suffix: str = "",
            single_step: int = 1,
        ) -> None:
            control = QSpinBox(dialog)
            control.setRange(minimum, maximum)
            control.setValue(values[key])
            control.setSingleStep(single_step)
            if single_step > 1:
                control.editingFinished.connect(
                    lambda field=control, step=single_step, low=minimum, high=maximum: field.setValue(
                        max(
                            low,
                            min(
                                high,
                                low + ((field.value() - low + step // 2) // step) * step,
                            ),
                        )
                    )
                )
            if suffix:
                control.setSuffix(suffix)
            controls[key] = control
            form.addRow(label, control)

        def add_check_option(key: str, label: str) -> None:
            control = QCheckBox(label, dialog)
            control.setChecked(bool(values[key]))
            controls[key] = control
            form.addRow(control)

        format_specs = tuple(
            spec
            for spec in SHP_FRAME_EXPORT_FORMAT_PARAMETERS
            if image_format in spec.formats
        )
        option_status = InlineMessageFrame(dialog)
        has_choice_status = any(
            spec.preference.editor == "choice"
            and bool(spec.preference.tooltip)
            for spec in format_specs
        )
        if not format_specs:
            message = QLabel(
                self.tr("This format has no additional encoding parameters."),
                dialog,
            )
            message.setWordWrap(True)
            layout.addWidget(message)

        for spec in format_specs:
            key = spec.setting_name
            preference = spec.preference
            label = QCoreApplication.translate(
                "ShpFrameExportDialog",
                spec.dialog_label,
            )
            if preference.editor == "integer":
                add_option(
                    key,
                    label,
                    spec.minimum_for_format(image_format),
                    spec.maximum_for_format(image_format),
                    spec.suffix,
                    spec.step_for_format(image_format),
                )
            elif preference.editor == "choice":
                control = RoundedComboBox(dialog)
                for choice in preference.choices:
                    control.addItem(
                        QCoreApplication.translate(
                            "ShpFrameExportDialog",
                            choice.label,
                        ),
                        choice.value,
                    )
                control.setCurrentIndex(
                    max(0, control.findData(values[key]))
                )
                control.status_tip_changed.connect(
                    option_status.set_message
                )
                controls[key] = control
                form.addRow(label, control)
            elif preference.editor == "boolean":
                add_check_option(key, label)

            control = controls.get(key)
            if control is not None and preference.tooltip:
                tooltip = QCoreApplication.translate(
                    "PreferencesDialog",
                    preference.tooltip,
                )
                control.setToolTip(tooltip)
                field_label = form.labelForField(control)
                if field_label is not None:
                    field_label.setToolTip(tooltip)
                if isinstance(control, RoundedComboBox):
                    control.view().setMouseTracking(True)
                    for index in range(control.count()):
                        control.setItemData(
                            index,
                            tooltip,
                            Qt.ItemDataRole.StatusTipRole,
                        )

        for spec in format_specs:
            if spec.enabled_by is None:
                continue
            selector = controls.get(spec.enabled_by)
            target = controls.get(spec.setting_name)
            if not isinstance(selector, RoundedComboBox) or target is None:
                continue

            def update_dependent_control(
                *_args,
                source=selector,
                dependent=target,
                expected=spec.enabled_value,
            ) -> None:
                dependent.setEnabled(source.currentData() == expected)

            selector.currentIndexChanged.connect(update_dependent_control)
            update_dependent_control()
        layout.addLayout(form)
        if has_choice_status:
            layout.addWidget(option_status)
        reset_button = ApplicationPushButton(
            self.tr("Reset"),
            dialog,
        )
        buttons = ApplicationDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Ok,
            Qt.Orientation.Horizontal,
            dialog,
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        def current_format_values() -> dict[str, object]:
            return {
                key: (
                    control.value()
                    if isinstance(control, QSpinBox)
                    else control.isChecked()
                    if isinstance(control, QCheckBox)
                    else control.currentData()
                )
                for key, control in controls.items()
            }

        format_defaults = {
            spec.setting_name: spec.preference.default
            for spec in format_specs
        }

        def refresh_reset_button_state(*_args) -> None:
            reset_button.setEnabled(
                current_format_values() != format_defaults
            )

        def reset_format_options() -> None:
            self._reset_format_options_in_dialog(
                values,
                controls,
                format_specs,
            )
            refresh_reset_button_state()

        for control in controls.values():
            if isinstance(control, QCheckBox):
                control.toggled.connect(refresh_reset_button_state)
            elif isinstance(control, QSpinBox):
                control.valueChanged.connect(refresh_reset_button_state)
            else:
                control.currentIndexChanged.connect(refresh_reset_button_state)
        reset_button.clicked.connect(reset_format_options)
        reset_button.setVisible(bool(format_specs))
        refresh_reset_button_state()

        button_row = QHBoxLayout()
        button_row.addWidget(reset_button)
        button_row.addStretch(1)
        button_row.addWidget(buttons)
        layout.addLayout(button_row)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        for key, control in controls.items():
            values[key] = (
                control.value()
                if isinstance(control, QSpinBox)
                else control.isChecked()
                if isinstance(control, QCheckBox)
                else control.currentData()
            )
        self._format_settings = values
        self._export_preview.set_animation_fixed_interval_ms(
            self._format_settings["animation_frame_duration_ms"]
        )
        self._update_format_info()
        self._refresh_selection()

    @staticmethod
    def _reset_format_options_in_dialog(
        values: dict[str, object],
        controls: dict[str, QCheckBox | QSpinBox | RoundedComboBox],
        format_specs: tuple[ShpFrameExportParameterSpec, ...],
    ) -> None:
        for spec in format_specs:
            key = spec.setting_name
            control = controls.get(key)
            if control is None:
                continue
            values[key] = spec.preference.default
            if isinstance(control, QSpinBox):
                control.setValue(values[key])
            elif isinstance(control, QCheckBox):
                control.setChecked(bool(values[key]))
            else:
                control.setCurrentIndex(control.findData(values[key]))

    def _build_options(self) -> ShpFrameExportOptions:
        destination = self._destination.text().strip()
        if not destination:
            destination = str(self._preferences["output_directory"])
        separator = self._separator.text()
        if not separator:
            separator = str(self._preferences["separator"])
        filename_prefix = self._filename_prefix.text().strip()
        try:
            excluded_frame_ranges = parse_frame_exclusion_ranges(
                self._excluded_frames.text()
            )
        except ValueError as exc:
            raise ValueError(
                self.tr(
                    "Invalid frame exclusion syntax. Use frame numbers or ranges, for example 3, 7-9 or 3、7–9."
                )
            ) from exc
        image_format = str(self._image_format.currentData())
        if image_format == "jpg":
            image_format = str(self._format_settings["jpeg_suffix"])
        elif image_format == "tif":
            image_format = str(self._format_settings["tiff_suffix"])
        animation_output = image_format in {"gif", "webp"}
        playback_mode, game_mode, speed_level, custom_speed_fps = (
            self._export_preview.animation_playback_preferences()
        )
        animation_timing_mode = (
            (
                ANIMATION_EXPORT_FIXED_DURATION
                if playback_mode == ANIMATION_PLAYBACK_FIXED
                else ANIMATION_EXPORT_RA2_YR
            )
            if animation_output
            else ANIMATION_EXPORT_AUTO
        )
        return ShpFrameExportOptions(
            destination_directory=Path(destination).expanduser(),
            frame_start=self._frame_start.value(),
            frame_end=self._frame_end.value(),
            excluded_frame_ranges=excluded_frame_ranges,
            filename_prefix=filename_prefix or None,
            separator=separator,
            numbering=self._numbering_mode,
            minimum_frame_digits=self._minimum_frame_digits,
            image_format=image_format,
            image_quality=self._format_settings["image_quality"],
            animation_frame_duration_ms=(
                self._animation_frame_duration_for_format(image_format)
            ),
            animation_frame_rate=None,
            animation_timing_mode=animation_timing_mode,
            animation_game_mode=game_mode,
            animation_speed_level=speed_level,
            animation_custom_speed_fps=custom_speed_fps,
            animation_sequence_selections=(
                self._export_preview.shp_segment_selections()
            ),
            animation_sequence_mode=(
                self._export_preview.shp_animation_sequence_mode()
            ),
            animation_loop_mode=(
                self._export_preview.shp_animation_loop_mode()
            ),
            animation_loop_enabled=(
                self._export_preview.shp_animation_loop_enabled()
            ),
            png_compression=self._format_settings["png_compression"],
            tiff_compression=self._format_settings["tiff_compression"],
            gif_colors=self._format_settings["gif_colors"],
            create_subfolder=self._create_subfolder.isChecked(),
            transparent_index=(
                self._snapshot[3] if self._snapshot is not None else False
            ),
            combine_shadow_frames=(
                self._snapshot[4] if self._snapshot is not None else False
            ),
            exclude_empty_frames=self._export_preview.exclude_empty_frames(),
            shadow_color=self._export_preview.shp_shadow_color(),
            overwrite=self._overwrite_existing.isChecked(),
        )

    def _validate_options(
        self,
        options: ShpFrameExportOptions,
    ) -> tuple[int, ...]:
        frame_numbers = self._selected_frames(options)
        self._validate_output_paths(options, frame_numbers)
        return frame_numbers

    def _selected_frames(
        self,
        options: ShpFrameExportOptions,
    ) -> tuple[int, ...]:
        snapshot = self._snapshot
        if snapshot is None:
            raise ValueError(self.tr("No supported SHP preview is selected."))
        if self._frame_start.value() > self._frame_end.value():
            raise ValueError(self.tr("The first frame must not be after the last frame."))
        if any(
            start > self._frame_count or end > self._frame_count
            for start, end in options.excluded_frame_ranges
        ):
            raise ValueError(
                self.tr("Excluded frame ranges must be within 1 and {0}.").format(
                    self._frame_count
                )
            )
        excluded_frames = {
            frame
            for start, end in options.excluded_frame_ranges
            for frame in range(start, end + 1)
        }
        if all(
            frame in excluded_frames
            for frame in range(
                self._frame_start.value(),
                self._frame_end.value() + 1,
            )
        ):
            raise ValueError(
                self.tr("The selected frame range contains no frames to export.")
            )
        try:
            frame_numbers = selected_shp_frame_numbers_for_result(
                snapshot[1],
                options,
            )
        except ApplicationApiError as exc:
            if "contains no frames" in exc.message:
                raise ValueError(
                    self.tr("The selected frame range contains no frames to export.")
                ) from exc
            raise ValueError(str(exc)) from exc
        return frame_numbers

    def _validate_output_paths(
        self,
        options: ShpFrameExportOptions,
        frame_numbers: tuple[int, ...],
    ) -> None:
        snapshot = self._snapshot
        if snapshot is None:
            raise ValueError(self.tr("No supported SHP preview is selected."))
        if options.image_format in {"gif", "webp"}:
            _base_frames, _indices, repeat_start_index = (
                resolve_shp_export_animation_sequence(
                    snapshot[1],
                    frame_numbers,
                    options,
                )
            )
            if (
                options.animation_loop_enabled
                and repeat_start_index is not None
                and repeat_start_index > 0
            ):
                raise ValueError(
                    self.tr(
                        "GIF and WebP can only repeat from the first frame. This SHP has an infinite segment loop that starts later. Choose Ignore segment loop rules or turn off Loop to export one pass."
                    )
                )
            try:
                animation_export_frame_durations_ms(
                    snapshot[1],
                    frame_numbers,
                    options,
                    options.image_format,
                )
            except ApplicationApiError as exc:
                message = exc.message
                if "Rate does not advance frames" in message:
                    message = self.tr(
                        "This animation's Rate does not advance frames in RA2/YR timing mode. Choose a fixed duration or FPS instead."
                    )
                elif "timing precision supports" in message:
                    maximum = 100 if options.image_format == "gif" else 1000
                    message = self.tr(
                        "{0} timing precision supports 0.1..{1} FPS. Choose a slower profile, fixed duration, or a higher-precision format."
                    ).format(options.image_format.upper(), maximum)
                raise ValueError(message) from exc
        try:
            targets = shp_frame_output_paths(
                snapshot[0],
                frame_numbers,
                options,
            )
        except ApplicationApiError as exc:
            localized_errors = {
                "The filename prefix contains characters that cannot be used in a filename.": self.tr(
                    "The filename prefix contains characters that cannot be used in a filename."
                ),
                "The frame-number separator contains characters that cannot be used in a filename.": self.tr(
                    "The frame-number separator contains characters that cannot be used in a filename."
                ),
                "GIF frame duration must be within 10..10000 ms in 10 ms increments.": self.tr(
                    "GIF frame duration must be within 10..10000 ms in 10 ms increments."
                ),
                "WEBP frame duration must be within 1..10000 ms.": self.tr(
                    "WebP frame duration must be within 1..10000 ms."
                ),
            }
            raise ValueError(localized_errors.get(exc.message, str(exc))) from exc
        output_directory = targets[0].parent
        existing_parent = output_directory
        while (
            not existing_parent.exists()
            and existing_parent != existing_parent.parent
        ):
            existing_parent = existing_parent.parent
        if existing_parent.exists() and not existing_parent.is_dir():
            raise ValueError(
                self.tr("The output folder or one of its parent paths is not a folder.")
            )
        if existing_parent.exists() and not os.access(existing_parent, os.W_OK):
            raise ValueError(
                self.tr("The output folder is not writable: {0}").format(
                    existing_parent
                )
            )
        if existing_parent.exists() and not options.overwrite:
            existing = [
                path for path in targets if path.exists() or path.is_symlink()
            ]
            if existing:
                raise ValueError(
                    self.tr("Output files already exist, and overwrite is disabled: {0}").format(
                        existing[0].name
                    )
                )
        non_file_targets = [
            path
            for path in targets
            if (path.exists() or path.is_symlink())
            and not (path.is_file() or path.is_symlink())
        ]
        if non_file_targets:
            raise ValueError(
                self.tr("An output path is not a regular file: {0}").format(
                    non_file_targets[0].name
                )
            )

    def _refresh_selection(self, *_args) -> None:
        if self._suppress_filter_refresh:
            return
        previous_current_frame = (
            self._export_preview.current_shp_frame_number()
        )
        previous_selected_frames = self._selected_preview_frames()
        frame_numbers: tuple[int, ...] = ()
        validation_error: str | None = None
        try:
            options = self._build_options()
            frame_numbers = self._selected_frames(options)
        except (OSError, ValueError, ApplicationApiError) as exc:
            validation_error = str(exc)

        self._selected_frame_numbers = frame_numbers
        self._export_preview.set_shp_export_loop_mode_supported(
            self._animation_loop_mode_supported_for_current_export()
        )
        self._preview_model.set_preview(
            self._snapshot,
            self._selected_frame_numbers,
            str(self._image_format.currentData()),
            shadow_color=self._export_preview.shp_shadow_color(),
        )
        current_frame = self._export_preview.set_shp_frame_filter(
            self._selected_frame_numbers,
            current_frame_number=previous_current_frame,
        )
        self._sync_filtered_frame_selection(
            current_frame,
            previous_selected_frames,
        )
        has_frames = bool(self._selected_frame_numbers)
        self._preview_view.setVisible(has_frames)
        self._preview_empty.setVisible(not has_frames)
        self._preview_empty.setText(
            self.tr("No frames are available to preview with the current filters.")
        )

        if validation_error is None and self._selected_frame_numbers:
            try:
                options = self._build_options()
                self._validate_output_paths(options, frame_numbers)
            except (OSError, ValueError, ApplicationApiError) as exc:
                validation_error = str(exc)

        self._export_validation_error = validation_error
        if validation_error is not None:
            self._set_base_result_message(validation_error, "error")
        else:
            result_message = self.tr("{0} frames selected.").format(
                len(frame_numbers)
            )
            if (
                str(self._image_format.currentData())
                in MULTI_FRAME_SHP_FRAME_IMAGE_FORMATS
            ):
                result_message = (
                    self.tr(
                        "{0} frames selected; one file will contain them all."
                    ).format(len(frame_numbers))
                )
            self._set_base_result_message(result_message, "success")
        self._sync_export_button_state()

        self._update_shadow_merge_availability()

    def _set_base_result_message(self, message: str, kind: str) -> None:
        self._base_result_message = message
        self._base_result_kind = kind
        self._refresh_result_message()

    def _on_preview_hover_status_changed(self, message: str) -> None:
        self._preview_hover_status = message
        self._refresh_result_message()

    def _refresh_result_message(self) -> None:
        if self._preview_hover_status:
            self._result_label.set_message(
                self._preview_hover_status,
                kind="info",
            )
            return
        self._result_label.set_message(
            self._base_result_message,
            kind=self._base_result_kind,
        )

    def set_export_running(self, running: bool) -> None:
        self._export_running = bool(running)
        self._sync_export_button_state()

    def _sync_export_button_state(self) -> None:
        if self._export_button is None:
            return
        self._export_button.setEnabled(
            not self._export_running
            and self._export_validation_error is None
            and bool(self._selected_frame_numbers)
        )

    def _sync_filtered_frame_selection(
        self,
        current_frame: int | None,
        previous_selected_frames: tuple[int, ...],
    ) -> None:
        selection = self._preview_view.selectionModel()
        self._syncing_frame_selection = True
        selection.clearSelection()
        selected_frames = tuple(
            frame_number
            for frame_number in previous_selected_frames
            if frame_number in self._selected_frame_numbers
        )
        if not selected_frames and current_frame is not None:
            selected_frames = (current_frame,)
        for frame_number in selected_frames:
            row = self._selected_frame_numbers.index(frame_number)
            selection.select(
                self._preview_model.index(row, 0),
                QItemSelectionModel.SelectionFlag.Select
                | QItemSelectionModel.SelectionFlag.Rows,
            )
        if current_frame is None:
            selection.setCurrentIndex(
                QModelIndex(),
                QItemSelectionModel.SelectionFlag.NoUpdate,
            )
        else:
            row = self._selected_frame_numbers.index(current_frame)
            index = self._preview_model.index(row, 0)
            selection.setCurrentIndex(
                index,
                QItemSelectionModel.SelectionFlag.NoUpdate,
            )
            self._preview_view.scrollTo(
                index,
                QAbstractItemView.ScrollHint.EnsureVisible,
            )
        self._syncing_frame_selection = False

    def _on_filtered_frame_current_changed(
        self,
        current: QModelIndex,
        _previous: QModelIndex,
    ) -> None:
        if self._syncing_frame_selection or not current.isValid():
            return
        frame_number = current.data(Qt.ItemDataRole.UserRole)
        if isinstance(frame_number, int):
            self._export_preview.set_current_shp_frame(frame_number)

    def _on_export_preview_frame_changed(
        self,
        frame_number: int,
    ) -> None:
        if frame_number not in self._selected_frame_numbers:
            return
        row = self._selected_frame_numbers.index(frame_number)
        index = self._preview_model.index(row, 0)
        self._syncing_frame_selection = True
        self._preview_view.selectionModel().setCurrentIndex(
            index,
            QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        self._preview_view.scrollTo(
            index,
            QAbstractItemView.ScrollHint.EnsureVisible,
        )
        self._syncing_frame_selection = False

    def _update_shadow_merge_availability(self) -> None:
        result = self._snapshot[1] if self._snapshot is not None else None
        if (
            result is None
            or not result.is_shp
            or len(result.frames) < 2
            or len(result.frames) % 2
        ):
            self._export_preview.set_export_shadow_merge_available(False)
            return

        half_frame_count = len(result.frames) // 2
        selected_frames = set(self._selected_frame_numbers)
        if self._snapshot[4]:
            compatible = all(
                1 <= frame_number <= half_frame_count
                for frame_number in selected_frames
            )
        else:
            compatible = all(
                (frame_number in selected_frames)
                == (frame_number + half_frame_count in selected_frames)
                for frame_number in range(1, half_frame_count + 1)
            )

        self._export_preview.set_export_shadow_merge_available(
            compatible,
            show_unavailable_tooltip=not compatible,
        )

    def _request_export(self) -> None:
        if (
            self._export_button is None
            or self._export_running
            or not self._export_button.isEnabled()
        ):
            return
        self.export_requested.emit()

    def _show_preview_context_menu(self, position: QPoint) -> None:
        index = self._preview_view.indexAt(position)
        if not index.isValid() or index.data(Qt.ItemDataRole.UserRole) is None:
            return
        selection = self._preview_view.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.NoUpdate
        if not selection.isSelected(index):
            flags = (
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows
            )
        selection.setCurrentIndex(index, flags)
        selected_frames = self._selected_preview_frames()
        if not selected_frames:
            return
        menu = RoundedMenu(parent=self)
        exclude_action = menu.addAction(self.tr("Exclude selected frames"))
        exclude_action.triggered.connect(self._exclude_selected_frames)
        keep_only_action = menu.addAction(self.tr("Keep selected frames only"))
        keep_only_action.triggered.connect(self._keep_selected_frames_only)
        menu.exec(self._preview_view.viewport().mapToGlobal(position))
        menu.deleteLater()

    def _selected_preview_frames(self) -> tuple[int, ...]:
        selection = self._preview_view.selectionModel()
        if selection is None:
            return ()
        return tuple(
            sorted(
                {
                    frame_number
                    for index in selection.selectedIndexes()
                    if isinstance(
                        frame_number := index.data(Qt.ItemDataRole.UserRole),
                        int,
                    )
                }
            )
        )

    def _exclude_selected_frames(self) -> None:
        selected_frames = self._selected_preview_frames()
        if not selected_frames:
            return
        excluded_frames = {
            frame
            for start, end in parse_frame_exclusion_ranges(
                self._excluded_frames.text()
            )
            for frame in range(start, end + 1)
        }
        excluded_frames.update(selected_frames)
        ordered_frames = sorted(excluded_frames)
        ranges: list[tuple[int, int]] = []
        for frame_number in ordered_frames:
            if ranges and frame_number == ranges[-1][1] + 1:
                ranges[-1] = (ranges[-1][0], frame_number)
            else:
                ranges.append((frame_number, frame_number))
        self._excluded_frames.setText(
            ";".join(
                str(start) if start == end else f"{start}-{end}"
                for start, end in ranges
            )
        )

    def _keep_selected_frames_only(self) -> None:
        selected_frames = self._selected_preview_frames()
        if not selected_frames:
            return
        self._replace_frame_filter(selected_frames, self._frame_count)
        self._refresh_selection()

    def _browse_for_destination(self) -> None:
        initial_directory = self._destination.text().strip() or str(
            self._preferences["output_directory"]
        )
        selected = QFileDialog.getExistingDirectory(
            self,
            self.tr("Choose output folder"),
            initial_directory,
        )
        if selected:
            self._destination.setText(selected)

    def _save_preferences(self, *_args) -> None:
        destination = self._destination.text().strip()
        if destination:
            try:
                output_directory = Path(destination).expanduser()
                existing_parent = output_directory
                while (
                    not existing_parent.exists()
                    and existing_parent != existing_parent.parent
                ):
                    existing_parent = existing_parent.parent
                destination_is_valid = (
                    existing_parent.exists()
                    and existing_parent.is_dir()
                    and os.access(existing_parent, os.W_OK)
                )
            except (OSError, ValueError):
                destination_is_valid = False
            if destination_is_valid:
                self._settings.set_preference(
                    _PREFERENCE_PREFIX + "outputDirectory",
                    destination,
                )
        separator = self._separator.text()
        if separator:
            try:
                shp_frame_output_paths(
                    "SHP.shp",
                    (1,),
                    ShpFrameExportOptions(
                        destination_directory=Path("."),
                        filename_prefix="SHP",
                        separator=separator,
                    ),
                )
            except ApplicationApiError:
                pass
            else:
                self._settings.set_preference(
                    _PREFERENCE_PREFIX + "separator",
                    separator,
                )
        self._settings.set_preference(
            _PREFERENCE_PREFIX + "imageFormat",
            str(self._image_format.currentData()),
        )
        for spec in SHP_FRAME_EXPORT_FORMAT_PARAMETERS:
            self._settings.set_preference(
                spec.preference.key,
                self._format_settings[spec.setting_name],
            )
        self._settings.set_preference(
            _PREFERENCE_PREFIX + "numbering",
            self._numbering_mode,
        )
        self._settings.set_preference(
            _PREFERENCE_PREFIX + "minimumFrameDigits",
            self._minimum_frame_digits,
        )
        self._settings.set_preference(
            _PREFERENCE_PREFIX + "createSubfolder",
            self._create_subfolder.isChecked(),
        )
        self._settings.set_preference(
            _PREFERENCE_PREFIX + "overwrite",
            self._overwrite_existing.isChecked(),
        )
        self._settings.sync()
