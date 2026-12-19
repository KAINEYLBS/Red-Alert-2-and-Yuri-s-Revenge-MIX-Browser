from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QListView,
    QSizePolicy,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from mix_browser.shared.button_style import (
    ApplicationPushButton as QPushButton,
    configure_dialog_button,
)
from mix_browser.shared.interaction_help import InteractionHelpCatalog
from mix_browser.shared.popup_controls import (
    RoundedMenu,
    bind_popup_menu_toggle,
)


_ICON_DIR = Path(__file__).resolve().parents[2] / "data" / "icons"
_FRAME_PICKER_ROW_HEIGHT = 32
_FRAME_PICKER_VISIBLE_ROWS = 5
_FRAME_PICKER_CENTER_ROW = _FRAME_PICKER_VISIBLE_ROWS // 2
_FRAME_PICKER_CONTENT_WIDTH = 192
_FRAME_PICKER_CONTENT_HEIGHT = 240


class _CompoundFocusFilter(QObject):
    def __init__(self, control: QWidget) -> None:
        super().__init__(control)
        self._control = control

    def eventFilter(self, watched, event) -> bool:
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            QTimer.singleShot(0, self._update_focus_state)
        return False

    def _update_focus_state(self) -> None:
        focus_widget = QApplication.focusWidget()
        focused = focus_widget is not None and (
            focus_widget is self._control
            or self._control.isAncestorOf(focus_widget)
        )
        if self._control.property("focused") == focused:
            return
        self._control.setProperty("focused", focused)
        self._control.style().unpolish(self._control)
        self._control.style().polish(self._control)


class _FrameWheelStepMixin:
    def _initialize_wheel_steps(self) -> None:
        self._angle_remainder = 0
        self._pixel_remainder = 0

    def _wheel_steps(self, event: QWheelEvent) -> int:
        angle_delta = event.angleDelta().y()
        if angle_delta:
            self._angle_remainder += angle_delta
            steps = int(self._angle_remainder / 120)
            self._angle_remainder -= steps * 120
            return -steps
        self._pixel_remainder += event.pixelDelta().y()
        steps = int(self._pixel_remainder / 40)
        self._pixel_remainder -= steps * 40
        return -steps


class _FrameNumberLineEdit(QLineEdit, _FrameWheelStepMixin):
    step_requested = Signal(int)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._initialize_wheel_steps()

    def wheelEvent(self, event: QWheelEvent) -> None:
        steps = self._wheel_steps(event)
        if steps:
            self.step_requested.emit(steps)
        event.accept()


class _FrameNumberDropdownButton(QToolButton):
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.height() < 12:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#d7dfe6"))
        pen.setWidthF(1.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(
            QPointF(0.7, 0),
            QPointF(0.7, self.height()),
        )


# @arch mix-browser.preview-frame-picker-window-model model | en: Maps only the five visible frame values around the current frame | zh: 仅映射当前帧附近可见的五个帧值
class _CenteredFrameNumberModel(QAbstractListModel):
    def __init__(self, source_model: QAbstractListModel, parent: QWidget) -> None:
        super().__init__(parent)
        self._source_model = source_model
        self._center_index = -1
        source_model.modelAboutToBeReset.connect(self.beginResetModel)
        source_model.modelReset.connect(self.endResetModel)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return _FRAME_PICKER_VISIBLE_ROWS

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        source_row = (
            self._center_index
            + index.row()
            - _FRAME_PICKER_CENTER_ROW
        )
        if not 0 <= source_row < self._source_model.rowCount():
            return None
        return self._source_model.data(
            self._source_model.index(source_row, 0),
            role,
        )

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        source_row = (
            self._center_index
            + index.row()
            - _FRAME_PICKER_CENTER_ROW
        )
        if not 0 <= source_row < self._source_model.rowCount():
            return Qt.ItemFlag.NoItemFlags
        return self._source_model.flags(self._source_model.index(source_row, 0))

    def set_center_index(self, index: int) -> None:
        if self._center_index == index:
            return
        self.beginResetModel()
        self._center_index = index
        self.endResetModel()


class _FramePickerDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        text = index.data(Qt.ItemDataRole.DisplayRole)
        if text is None:
            return

        is_current = index.row() == _FRAME_PICKER_CENTER_ROW
        painter.save()
        if is_current:
            highlight = option.rect.adjusted(5, 1, -5, -1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#dcefeb"))
            painter.drawRoundedRect(highlight, 4, 4)
            painter.setPen(QColor("#173b38"))
            font = painter.font()
            font.setBold(True)
            painter.setFont(font)
        else:
            painter.setPen(QColor("#536267"))
        painter.drawText(
            option.rect,
            Qt.AlignmentFlag.AlignCenter,
            str(text),
        )
        painter.restore()

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        return QSize(
            _FRAME_PICKER_CONTENT_WIDTH - 12,
            _FRAME_PICKER_ROW_HEIGHT,
        )


# @arch mix-browser.preview-frame-picker-view component | en: Scrolls through frame numbers while keeping the selected value centered | zh: 滚动浏览帧号并始终将选中值保持在中心
class _FramePickerListView(QListView, _FrameWheelStepMixin):
    step_requested = Signal(int)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._initialize_wheel_steps()
        self.setObjectName("frameNumberPickerList")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerItem
        )
        self.setFixedHeight(
            _FRAME_PICKER_ROW_HEIGHT * _FRAME_PICKER_VISIBLE_ROWS
        )
        self.setItemDelegate(_FramePickerDelegate(self))
        self.viewport().setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground,
            True,
        )
        self.setStyleSheet(
            """
            QListView#frameNumberPickerList {
                background: transparent;
                border: none;
            }
            """
        )

    def wheelEvent(self, event: QWheelEvent) -> None:
        steps = self._wheel_steps(event)
        if steps:
            self.step_requested.emit(steps)
        event.accept()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        height = self.viewport().height()
        if height <= 0:
            return
        tint = QColor("#e9eeee")
        gradient = QLinearGradient(0, 0, 0, height)
        for position, alpha in (
            (0.0, 225),
            (0.18, 155),
            (0.38, 0),
            (0.62, 0),
            (0.82, 155),
            (1.0, 225),
        ):
            color = QColor(tint)
            color.setAlpha(alpha)
            gradient.setColorAt(position, color)
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        panel = QRectF(self.viewport().rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rounded_panel = QPainterPath()
        rounded_panel.addRoundedRect(panel, 8, 8)
        painter.fillPath(rounded_panel, gradient)
        painter.setPen(QPen(QColor("#d7dfe6"), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(rounded_panel)


# @arch mix-browser.preview-frame-number-picker-popup component | en: Shows a fixed-height centered frame picker with endpoint shortcuts and a fading wheel list | zh: 显示固定高度、帧号居中的选择器，并提供端点跳转和渐隐滚动列表
class _FrameNumberPickerPopup(RoundedMenu):
    frame_selected = Signal(int)
    minimum_requested = Signal(int)
    maximum_requested = Signal(int)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent=parent.window())
        self.setObjectName("roundedMenu")
        self._frame_model: QAbstractListModel | None = None
        self._centered_model: _CenteredFrameNumberModel | None = None
        self._center_index = -1

        content = QWidget(self)
        content.setObjectName("frameNumberPickerPopupContent")
        content.setFixedSize(
            _FRAME_PICKER_CONTENT_WIDTH,
            _FRAME_PICKER_CONTENT_HEIGHT,
        )
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)

        self._minimum_button = QPushButton(content)
        configure_dialog_button(
            self._minimum_button,
            "neutral",
            minimum_width=0,
        )
        self._minimum_button.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self._minimum_button.clicked.connect(self._request_minimum)
        layout.addWidget(self._minimum_button)

        self._view = _FramePickerListView(content)
        self._view.step_requested.connect(self._step_by)
        self._view.clicked.connect(self._select_view_index)
        layout.addWidget(self._view)

        self._maximum_button = QPushButton(content)
        configure_dialog_button(
            self._maximum_button,
            "neutral",
            minimum_width=0,
        )
        self._maximum_button.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self._maximum_button.clicked.connect(self._request_maximum)
        layout.addWidget(self._maximum_button)

        content_action = QWidgetAction(self)
        content_action.setDefaultWidget(content)
        self.addAction(content_action)
        self.setFixedHeight(_FRAME_PICKER_CONTENT_HEIGHT + 16)
        self.setStyleSheet(
            """
            QWidget#frameNumberPickerPopupContent { background: transparent; }
            """
        )

    def set_model(self, model: QAbstractListModel) -> None:
        self._frame_model = model
        self._centered_model = _CenteredFrameNumberModel(model, self)
        self._view.setModel(self._centered_model)
        self._refresh_endpoints()

    def set_center_index(self, index: int) -> None:
        self._center_index = index
        if self._centered_model is None:
            return
        self._centered_model.set_center_index(index)
        self._view.setCurrentIndex(
            self._centered_model.index(_FRAME_PICKER_CENTER_ROW, 0)
        )
        self._view.viewport().update()
        self._refresh_endpoints()

    def popup_for_control(self, control: QWidget) -> None:
        anchor = QRect(control.mapToGlobal(QPoint(0, 0)), control.size())
        self.fit_width_to_contents(
            _FRAME_PICKER_CONTENT_WIDTH + 16,
            anchor,
            content_width=_FRAME_PICKER_CONTENT_WIDTH + 16,
        )
        screen = QApplication.screenAt(anchor.center())
        if screen is None:
            screen = QApplication.primaryScreen()
        x = anchor.left()
        y = anchor.bottom() + 1
        if screen is not None:
            available = screen.availableGeometry()
            x = min(
                max(available.left(), x),
                available.right() - self.width() + 1,
            )
            if y + self.height() > available.bottom() + 1:
                y = anchor.top() - self.height()
            y = min(
                max(available.top(), y),
                available.bottom() - self.height() + 1,
            )
        self.popup(QPoint(x, y))

    def _refresh_endpoints(self) -> None:
        model = self._frame_model
        count = model.rowCount() if model is not None else 0
        if count <= 0:
            self._minimum_button.setText(self.tr("Minimum"))
            self._maximum_button.setText(self.tr("Maximum"))
            self._minimum_button.setEnabled(False)
            self._maximum_button.setEnabled(False)
            return
        minimum = model.minimum_frame_number
        maximum = model.maximum_frame_number
        self._minimum_button.setText(
            self.tr("Minimum: %1").replace("%1", str(minimum))
        )
        self._maximum_button.setText(
            self.tr("Maximum: %1").replace("%1", str(maximum))
        )
        self._minimum_button.setToolTip(
            self.tr("Jump to the minimum available frame.")
        )
        self._maximum_button.setToolTip(
            self.tr("Jump to the maximum available frame.")
        )
        has_current_frame = 0 <= self._center_index < count
        self._minimum_button.setEnabled(
            has_current_frame and self._center_index > 0
        )
        self._maximum_button.setEnabled(
            has_current_frame and self._center_index < count - 1
        )

    def _step_by(self, delta: int) -> None:
        if self._frame_model is None or not self._frame_model.rowCount():
            return
        self._center_index = min(
            max(0, self._center_index + delta),
            self._frame_model.rowCount() - 1,
        )
        self.frame_selected.emit(self._center_index)

    def _request_minimum(self) -> None:
        if self._frame_model is None:
            return
        minimum = self._frame_model.minimum_frame_number
        if minimum is not None:
            row = self._frame_model.row_for_frame_number(minimum)
            if row >= 0:
                self.minimum_requested.emit(row)

    def _request_maximum(self) -> None:
        if self._frame_model is None:
            return
        maximum = self._frame_model.maximum_frame_number
        if maximum is not None:
            row = self._frame_model.row_for_frame_number(maximum)
            if row >= 0:
                self.maximum_requested.emit(row)

    def _select_view_index(self, index: QModelIndex) -> None:
        frame_index = (
            self._center_index
            + index.row()
            - _FRAME_PICKER_CENTER_ROW
        )
        if (
            self._frame_model is None
            or not 0 <= frame_index < self._frame_model.rowCount()
        ):
            return
        self.frame_selected.emit(frame_index)
        self.close()


# @arch mix-browser.preview-frame-number-picker component | en: Combines editable frame input, a dropdown button, and a centered frame number picker | zh: 组合可编辑帧号输入框、下拉按钮和居中帧号选择器
class FrameNumberPickerControl(QFrame):
    currentIndexChanged = Signal(int)

    def __init__(
        self,
        parent: QWidget,
        *,
        control_height: int,
        interaction_help: InteractionHelpCatalog | None = None,
        interaction_group: str = "Image and model previews",
    ) -> None:
        super().__init__(parent)
        self.setObjectName("frameNumberPickerControl")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setFrameShadow(QFrame.Shadow.Plain)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedSize(88, control_height)
        self.setSizePolicy(
            QSizePolicy.Policy.Fixed,
            QSizePolicy.Policy.Fixed,
        )
        self._model: QAbstractListModel | None = None
        self._current_index = -1
        self._updating_text = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.field = _FrameNumberLineEdit(self)
        self.field.setObjectName("frameNumberPickerField")
        self.field.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.field.setFixedHeight(control_height - 2)
        self.field.setAccessibleName(self.tr("Frame number"))
        self.field.setToolTip(self.tr("Enter a frame number and press Enter."))
        self.field.editingFinished.connect(self._commit_text)
        self.field.step_requested.connect(self._step_frame_by)
        layout.addWidget(self.field, 1)

        self.dropdown_button = _FrameNumberDropdownButton(self)
        self.dropdown_button.setObjectName("frameNumberPickerDropdownButton")
        self.dropdown_button.setIcon(QIcon(str(_ICON_DIR / "chevron-down.svg")))
        self.dropdown_button.setIconSize(QSize(14, 14))
        self.dropdown_button.setFixedSize(28, control_height - 2)
        self.dropdown_button.setAccessibleName(self.tr("Choose a frame"))
        self.dropdown_button.setToolTip(self.tr("Choose a frame"))
        layout.addWidget(self.dropdown_button)

        self._popup = _FrameNumberPickerPopup(self)
        self._popup.frame_selected.connect(self.setCurrentIndex)
        self._popup.minimum_requested.connect(self.setCurrentIndex)
        self._popup.maximum_requested.connect(self.setCurrentIndex)
        self.dropdown_button.clicked.connect(self._show_picker)
        bind_popup_menu_toggle(self.dropdown_button, self._popup)

        focus_filter = _CompoundFocusFilter(self)
        self._focus_filter = focus_filter
        self.field.installEventFilter(focus_filter)
        self.dropdown_button.installEventFilter(focus_filter)

        self.setStyleSheet(
            """
            QFrame#frameNumberPickerControl {
                color: #263238;
                background: #ffffff;
                border: 1px solid #c8d3d5;
                border-radius: 4px;
            }
            QFrame#frameNumberPickerControl:hover {
                border-color: #9fb8b8;
            }
            QFrame#frameNumberPickerControl[focused="true"] {
                border-color: #0f766e;
            }
            QLineEdit#frameNumberPickerField {
                color: #263238;
                background: transparent;
                border: none;
                border-radius: 0px;
                padding: 4px 8px;
                selection-background-color: #dcefeb;
            }
            QToolButton#frameNumberPickerDropdownButton {
                color: #34434a;
                background: transparent;
                border: none;
                padding: 0px;
            }
            QToolButton#frameNumberPickerDropdownButton:hover,
            QToolButton#frameNumberPickerDropdownButton:pressed,
            QToolButton#frameNumberPickerDropdownButton:focus {
                background: transparent;
                border: none;
            }
            QToolButton#frameNumberPickerDropdownButton:disabled {
                background: transparent;
            }
            """
        )

        if interaction_help is not None:
            entry_id = "mix-browser.preview-frame-picker-wheel"
            if not interaction_help.entries(entry_ids=(entry_id,)):
                interaction_help.register_gesture(
                    entry_id,
                    self.tr(
                        "Use the mouse wheel over the frame field or picker popup"
                    ),
                    self.tr("Select the previous or next available frame."),
                    group=interaction_group,
                    include_in_global_guide=False,
                )

    def setModel(self, model: QAbstractListModel) -> None:
        self._model = model
        self._popup.set_model(model)

    def model(self) -> QAbstractListModel | None:
        return self._model

    def currentIndex(self) -> int:
        return self._current_index

    def setCurrentIndex(self, index: int) -> None:
        row_count = self._model.rowCount() if self._model is not None else 0
        index = index if 0 <= index < row_count else -1
        previous = self._current_index
        self._current_index = index
        self._updating_text = True
        if index >= 0 and self._model is not None:
            text = self._model.data(
                self._model.index(index, 0),
                Qt.ItemDataRole.DisplayRole,
            )
            self.field.setText(str(text))
        else:
            self.field.clear()
        self._updating_text = False
        self._popup.set_center_index(index)
        if previous != index:
            self.currentIndexChanged.emit(index)

    def _commit_text(self) -> None:
        if self._updating_text or self._model is None:
            return
        try:
            frame_number = int(self.field.text().strip(), 10)
        except ValueError:
            self.setCurrentIndex(self._current_index)
            return
        row = self._model.row_for_frame_number(frame_number)
        if row < 0:
            self.setCurrentIndex(self._current_index)
            return
        self.setCurrentIndex(row)

    def _step_frame_by(self, delta: int) -> None:
        row_count = self._model.rowCount() if self._model is not None else 0
        if row_count <= 0:
            return
        self.setCurrentIndex(
            min(max(0, self._current_index + delta), row_count - 1)
        )

    def _show_picker(self) -> None:
        if self._popup.isVisible():
            self._popup.close()
            return
        self._popup.set_center_index(self._current_index)
        self._popup.popup_for_control(self)
