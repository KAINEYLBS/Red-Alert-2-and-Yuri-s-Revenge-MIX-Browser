from __future__ import annotations

import ctypes
import json
import os
import sys
from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QEasingCurve,
    QObject,
    QPropertyAnimation,
    QPoint,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from mix_browser.shared.button_style import ApplicationPushButton as QPushButton
from mix_browser.shared.application_style import apply_application_style
from mix_browser.shared.connected_tabs import (
    DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
    tab_page_height_for_width,
)
from mix_browser.shared.localization import install_translations
from mix_browser.shared.window_fade import WindowOpacityFader


def _open_parent_process_handle(
    parent_pid: int | None,
) -> tuple[Any | None, Any | None]:
    if os.name != "nt" or parent_pid is None:
        return None, None
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = (
        wintypes.DWORD,
        wintypes.BOOL,
        wintypes.DWORD,
    )
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    handle = kernel32.OpenProcess(0x00100000, False, parent_pid)
    return kernel32, handle


# @arch mix-browser.progress-helper-task-item component | en: Displays one task's message, optional progress, and cancellation control | zh: 显示单项任务的说明、可选进度和取消控件
class _TaskProgressItem(QWidget):
    cancel_requested = Signal(str)
    finished = Signal(str)

    def __init__(self, task_id: str, parent: QWidget) -> None:
        super().__init__(parent)
        self._task_id = task_id
        self._cancelable = False
        self._total: int | None = None
        self.setObjectName("taskProgressItem")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self._title_label = QLabel(self)
        self._title_label.setObjectName("taskProgressTitle")
        self._title_label.setStyleSheet("font-weight: 600;")
        self._title_label.setMinimumWidth(0)
        self._title_label.setWordWrap(True)
        self._message_label = QLabel(self)
        self._message_label.setWordWrap(True)
        self._progress_slot = QWidget(self)
        progress_slot_layout = QVBoxLayout(self._progress_slot)
        progress_slot_layout.setContentsMargins(0, 0, 0, 0)
        self._progress_bar = QProgressBar(self._progress_slot)
        self._progress_bar.setTextVisible(False)
        progress_slot_layout.addWidget(self._progress_bar)
        self._detail_label = QLabel(self)
        self._detail_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._detail_label.setStyleSheet("color: palette(mid); font-size: 9pt;")
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(9)
        title_row.addWidget(self._title_label, 1)
        title_row.addWidget(self._detail_label, 0)
        self._cancel_button = QPushButton(
            QCoreApplication.translate("TaskProgressDialog", "Cancel"),
            self,
        )
        cancel_size = self._cancel_button.sizeHint()
        self._cancel_button.setText(
            QCoreApplication.translate("TaskProgressDialog", "Cancelling...")
        )
        cancel_size = cancel_size.expandedTo(self._cancel_button.sizeHint())
        cancel_size = cancel_size.expandedTo(
            self._cancel_button.minimumSizeHint()
        )
        self._cancel_button.setText(
            QCoreApplication.translate("TaskProgressDialog", "Cancel")
        )
        self._cancel_button.setFixedSize(cancel_size)
        self._cancel_button.clicked.connect(self._request_cancel)
        detail_row = QHBoxLayout()
        detail_row.setContentsMargins(0, 0, 0, 0)
        detail_row.setSpacing(9)
        detail_row.addWidget(self._message_label, 1)
        detail_row.addWidget(self._cancel_button, 0)
        layout.addLayout(title_row)
        layout.addWidget(self._progress_slot)
        layout.addLayout(detail_row)

        self._finish_timer = QTimer(self)
        self._finish_timer.setSingleShot(True)
        self._finish_timer.timeout.connect(self._hide_finished_task)

    def apply_start(self, command: dict[str, Any]) -> None:
        self._finish_timer.stop()
        self._cancelable = bool(command.get("cancelable", True))
        self._cancel_button.setEnabled(self._cancelable)
        self._cancel_button.setVisible(self._cancelable)
        self._cancel_button.setText(
            QCoreApplication.translate("TaskProgressDialog", "Cancel")
        )
        self._message_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self._message_label.setStyleSheet("")
        title = str(command.get("title", ""))
        self._title_label.setText(title)
        self._message_label.setText(str(command.get("message", "")))
        self._set_progress(command)

    def update_task(self, command: dict[str, Any]) -> None:
        if "title" in command:
            self._title_label.setText(str(command["title"]))
        if "message" in command:
            self._message_label.setText(str(command["message"]))
        if "cancelable" in command:
            self._cancelable = bool(command["cancelable"])
            self._cancel_button.setVisible(self._cancelable)
            self._cancel_button.setEnabled(self._cancelable)
        if command.get("cancelling"):
            self._cancel_button.setText(
                QCoreApplication.translate("TaskProgressDialog", "Cancelling...")
            )
        if "mode" in command:
            self._set_progress(command)
        elif "completed" in command and self._total is not None:
            completed = int(command["completed"])
            self._progress_bar.setValue(
                min(1000, max(0, completed * 1000 // self._total))
            )
            self._set_detail(command.get("detail"), completed, self._total)

    def finish_task(self, command: dict[str, Any]) -> None:
        dismiss_delay_ms = max(0, int(command.get("dismiss_delay_ms", 0)))
        self._cancelable = False
        self._cancel_button.setEnabled(False)
        self._cancel_button.hide()
        if dismiss_delay_ms == 0:
            self.finished.emit(self._task_id)
            return
        message = command.get("message")
        if not isinstance(message, str) or not message:
            message = QCoreApplication.translate(
                "TaskProgressDialog",
                "Completed.",
            )
        self._message_label.setText(message)
        self._message_label.setStyleSheet(
            "color: palette(highlight); font-weight: 600;"
        )
        self._message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._progress_slot.hide()
        self._progress_bar.hide()
        self._detail_label.clear()
        self._detail_label.hide()
        self._finish_timer.start(dismiss_delay_ms)

    def _set_progress(self, command: dict[str, Any]) -> None:
        mode = str(command.get("mode", "indeterminate"))
        if mode == "none":
            self._progress_slot.hide()
            self._progress_bar.hide()
            self._detail_label.hide()
            self._total = None
            return
        self._progress_slot.show()
        self._progress_bar.show()
        if mode == "indeterminate":
            self._progress_bar.setRange(0, 0)
            self._detail_label.hide()
            self._total = None
            return
        total = command.get("total")
        if not isinstance(total, int) or total <= 0:
            self._progress_bar.setRange(0, 0)
            self._detail_label.hide()
            self._total = None
            return
        self._total = total
        self._progress_bar.setRange(0, 1000)
        completed = int(command.get("completed", 0))
        self._progress_bar.setValue(
            min(1000, max(0, completed * 1000 // total))
        )
        self._detail_label.show()
        self._set_detail(command.get("detail"), completed, total)

    def _set_detail(self, detail: object, completed: int, total: int) -> None:
        if isinstance(detail, str) and detail:
            self._detail_label.setText(detail)
            return
        percent = min(100.0, max(0.0, completed * 100 / total))
        self._detail_label.setText(
            f"{_format_bytes(completed)} / {_format_bytes(total)} ({percent:.0f}%)"
        )

    def _request_cancel(self) -> None:
        if not self._cancelable:
            return
        self._cancelable = False
        self._cancel_button.setEnabled(False)
        self._cancel_button.setText(
            QCoreApplication.translate("TaskProgressDialog", "Cancelling...")
        )
        self.cancel_requested.emit(self._task_id)

    def _hide_finished_task(self) -> None:
        self._finish_timer.stop()
        self.finished.emit(self._task_id)


# @arch mix-browser.progress-helper-window component | en: Presents concurrent task items in one taskbar-free tool window | zh: 在单个不显示于任务栏的工具窗口中呈现并发任务
class _TaskProgressWindow(QDialog):
    cancel_requested = Signal(str)
    task_closing = Signal(str)
    task_hidden = Signal(str)
    close_requested = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._tasks: dict[str, _TaskProgressItem] = {}
        self._orphaned = False
        self._hiding = False
        self._pending_hidden_task_ids: list[str] = []
        self._animate_transitions = True
        self._maximum_height = DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedWidth(420)
        self.setMaximumHeight(self._maximum_height)
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        self._surface = QFrame(self)
        self._surface.setObjectName("taskProgressSurface")
        self._surface.setStyleSheet(
            "QFrame#taskProgressSurface {"
            "background: palette(window);"
            "border: 1px solid palette(mid);"
            "border-radius: 8px;"
            "}"
        )
        outer_layout.addWidget(self._surface)
        surface_layout = QVBoxLayout(self._surface)
        surface_layout.setContentsMargins(18, 16, 18, 12)
        surface_layout.setSpacing(9)
        self._task_container = QWidget(self._surface)
        self._task_layout = QVBoxLayout(self._task_container)
        self._task_layout.setContentsMargins(0, 0, 0, 0)
        self._task_layout.setSpacing(9)
        self._task_layout.addStretch(1)
        surface_layout.addWidget(self._task_container)
        self._error_title_label = QLabel(self._surface)
        self._error_title_label.setObjectName("taskProgressTitle")
        self._error_title_label.setStyleSheet("font-weight: 600;")
        self._error_title_label.hide()
        surface_layout.addWidget(self._error_title_label)
        self._error_message = QLabel(self._surface)
        self._error_message.setWordWrap(True)
        error_row = QWidget(self._surface)
        error_row_layout = QHBoxLayout(error_row)
        error_row_layout.setContentsMargins(0, 0, 0, 0)
        error_row_layout.setSpacing(9)
        error_row_layout.addWidget(self._error_message, 1)
        self._error_close_button = QPushButton(
            QCoreApplication.translate("TaskProgressDialog", "Close"),
            self._surface,
        )
        self._error_close_button.clicked.connect(self.close_requested.emit)
        error_row_layout.addWidget(self._error_close_button, 0)
        error_row.hide()
        surface_layout.addWidget(error_row)
        self._error_row = error_row
        self._height_animation = QPropertyAnimation(self, b"size", self)
        self._height_animation.setDuration(200)
        self._height_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._height_animation.finished.connect(self._settle_height)
        self._fader = WindowOpacityFader(self)
        self._fader.finished.connect(self._handle_fade_finished)

    def show_task(self, command: dict[str, Any]) -> None:
        task_id = str(command.get("task_id", ""))
        if not task_id:
            return
        if self._hiding:
            self._fader.stop()
            self._hiding = False
            self.setWindowOpacity(1.0)
            self._emit_pending_hidden_tasks()
        self._orphaned = False
        self._animate_transitions = bool(command.get("animate", True))
        already_visible = self.isVisible()
        self._constrain_maximum_height(command.get("position"))
        item = self._tasks.get(task_id)
        if item is None:
            item = _TaskProgressItem(task_id, self._task_container)
            item.cancel_requested.connect(self.cancel_requested)
            item.finished.connect(self.remove_task)
            self._tasks[task_id] = item
            self._rebuild_task_layout()
        item.apply_start(command)
        item.show()
        self._sync_height(animate=already_visible)
        if not already_visible:
            self.setWindowOpacity(0.0 if self._animate_transitions else 1.0)
            self._move_near_parent(command.get("position"))
        elif self._animate_transitions:
            self.setWindowOpacity(1.0)
        self.show()
        self.raise_()
        self.activateWindow()
        if not already_visible and self._animate_transitions:
            self._fader.fade_in()

    def update_task(self, command: dict[str, Any]) -> None:
        task_id = str(command.get("task_id", ""))
        item = self._tasks.get(task_id)
        if item is None:
            return
        item.update_task(command)
        self._sync_height(animate=True)

    def finish_task(self, command: dict[str, Any]) -> None:
        task_id = str(command.get("task_id", ""))
        item = self._tasks.get(task_id)
        if item is None:
            return
        item.finish_task(command)
        self._sync_height(animate=True)

    def remove_task(self, task_id: str) -> None:
        item = self._tasks.pop(task_id, None)
        if item is None:
            return
        item.deleteLater()
        self._rebuild_task_layout()
        if self._tasks:
            self._sync_height(animate=True)
            self.task_hidden.emit(task_id)
            return
        if self._hiding:
            self._pending_hidden_task_ids.append(task_id)
            return
        if not self.isVisible() or not self._animate_transitions:
            self.hide()
            self.task_hidden.emit(task_id)
            return
        self._hiding = True
        self._pending_hidden_task_ids.append(task_id)
        self.task_closing.emit(task_id)
        self._fader.fade_out()

    def closeEvent(self, event) -> None:
        if self._orphaned:
            event.accept()
            self.close_requested.emit()
            return
        for item in tuple(self._tasks.values()):
            item._request_cancel()
        event.ignore()

    def reject(self) -> None:
        for item in tuple(self._tasks.values()):
            item._request_cancel()

    def show_parent_error(self) -> None:
        self._fader.stop()
        self._hiding = False
        self._pending_hidden_task_ids.clear()
        self._orphaned = True
        self._animate_transitions = False
        self.setWindowOpacity(1.0)
        self._error_title_label.setText(
            QCoreApplication.translate(
                "TaskProgressDialog",
                "Main application exited unexpectedly",
            )
        )
        self._task_container.hide()
        self._error_message.setText(
            QCoreApplication.translate(
                "TaskProgressDialog",
                "The progress window lost its connection to the main "
                "application. Close this window.",
            )
        )
        self._error_title_label.show()
        self._error_row.show()
        self._sync_height(animate=False)
        self.show()
        self.raise_()
        self.activateWindow()

    def _move_near_parent(self, position: object) -> None:
        center = self._position_center(position)
        screen = QApplication.screenAt(center) or QApplication.primaryScreen()
        available = (
            screen.availableGeometry()
            if screen
            else QRect(0, 0, 1024, 768)
        )
        x = min(
            max(center.x() - self.width() // 2, available.left()),
            available.right() - self.width() + 1,
        )
        y = min(
            max(center.y() - self.height() // 2, available.top()),
            available.bottom() - self.height() + 1,
        )
        self.move(x, y)

    @staticmethod
    def _position_center(position: object) -> QPoint:
        if not isinstance(position, dict):
            screen = QApplication.primaryScreen()
            center = screen.availableGeometry().center() if screen else QPoint()
        else:
            center = QPoint(int(position.get("x", 0)), int(position.get("y", 0)))
        return center

    def _constrain_maximum_height(self, position: object) -> None:
        center = self._position_center(position)
        screen = QApplication.screenAt(center) or QApplication.primaryScreen()
        if screen is None:
            return
        available_height = max(1, screen.availableGeometry().height() - 16)
        self._maximum_height = min(
            DYNAMIC_TAB_DIALOG_MAXIMUM_HEIGHT,
            available_height,
        )
        self.setMaximumHeight(self._maximum_height)

    def _handle_fade_finished(self) -> None:
        if not self._hiding:
            return
        self._hiding = False
        self.hide()
        self._emit_pending_hidden_tasks()

    def _emit_pending_hidden_tasks(self) -> None:
        task_ids = tuple(self._pending_hidden_task_ids)
        self._pending_hidden_task_ids.clear()
        for task_id in task_ids:
            self.task_hidden.emit(task_id)

    def _rebuild_task_layout(self) -> None:
        while self._task_layout.count():
            self._task_layout.takeAt(0)
        for item in self._tasks.values():
            self._task_layout.addWidget(item)
        self._task_layout.addStretch(1)

    def _return_to_tasks(self) -> None:
        self._error_title_label.hide()
        self._error_row.hide()
        self._task_container.show()

    def _sync_height(self, *, animate: bool) -> None:
        for widget in (self._task_container, self._surface, self):
            widget.updateGeometry()
            layout = widget.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()
        self.ensurePolished()
        outer_layout = self.layout()
        surface_layout = self._surface.layout()
        if outer_layout is None or surface_layout is None:
            return
        outer_margins = outer_layout.contentsMargins()
        surface_margins = surface_layout.contentsMargins()
        content_width = max(
            0,
            self.width()
            - outer_margins.left()
            - outer_margins.right()
            - 2 * self._surface.frameWidth()
            - surface_margins.left()
            - surface_margins.right(),
        )
        visible_items = [
            surface_layout.itemAt(index).widget()
            for index in range(surface_layout.count())
            if surface_layout.itemAt(index).widget() is not None
            and not surface_layout.itemAt(index).widget().isHidden()
        ]
        content_height = 0
        for widget in visible_items:
            if widget is self._task_container:
                content_height += tab_page_height_for_width(
                    self._task_container,
                    content_width,
                )
            elif widget.hasHeightForWidth():
                content_height += widget.heightForWidth(content_width)
            else:
                content_height += widget.sizeHint().height()
        content_height += surface_layout.spacing() * max(
            0,
            len(visible_items) - 1,
        )
        natural_height = max(
            self.minimumSizeHint().height(),
            outer_margins.top()
            + outer_margins.bottom()
            + 2 * self._surface.frameWidth()
            + surface_margins.top()
            + surface_margins.bottom()
            + content_height,
        )
        target_height = min(self._maximum_height, natural_height)
        self._height_animation.stop()
        if not animate or not self.isVisible() or target_height == self.height():
            self.resize(self.width(), target_height)
            self._settle_height()
            return
        self._height_animation.setStartValue(self.size())
        self._height_animation.setEndValue(QSize(self.width(), target_height))
        self._height_animation.start()

    def _settle_height(self) -> None:
        if not self.isVisible():
            return
        geometry = self.geometry()
        screen = (
            QApplication.screenAt(geometry.center())
            or QApplication.primaryScreen()
        )
        if screen is None:
            return
        available = screen.availableGeometry().adjusted(8, 8, -8, -8)
        x = min(
            max(geometry.x(), available.left()),
            available.right() - geometry.width() + 1,
        )
        y = min(
            max(geometry.y(), available.top()),
            available.bottom() - geometry.height() + 1,
        )
        if x != geometry.x() or y != geometry.y():
            self.move(x, y)


# @arch mix-browser.progress-helper-controller component | en: Receives progress commands and manages task windows in the helper process | zh: 在辅助进程中接收进度命令并管理各任务窗口
class _ProgressHelper(QObject):
    def __init__(
        self,
        application: QApplication,
        socket: QLocalSocket,
        parent_pid: int | None,
    ) -> None:
        super().__init__(application)
        self._application = application
        self._socket = socket
        self._buffer = bytearray()
        self._window: _TaskProgressWindow | None = None
        self._task_windows: dict[str, _TaskProgressWindow] = {}
        self._parent_lost = False
        self._shutdown_requested = False
        self._kernel32, self._parent_process_handle = (
            _open_parent_process_handle(parent_pid)
        )
        self._parent_check_timer = QTimer(self)
        self._parent_check_timer.setInterval(1000)
        self._parent_check_timer.timeout.connect(self._check_parent_process)
        if self._parent_process_handle:
            self._parent_check_timer.start()
        socket.readyRead.connect(self._read_commands)
        socket.disconnected.connect(self._handle_parent_disconnected)
        self._application.aboutToQuit.connect(self._close_parent_process_handle)

    def _read_commands(self) -> None:
        if self._socket.state() is not QLocalSocket.LocalSocketState.ConnectedState:
            return
        self._buffer.extend(self._socket.readAll().data())
        while b"\n" in self._buffer:
            line, _, remainder = self._buffer.partition(b"\n")
            self._buffer = bytearray(remainder)
            try:
                command = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if isinstance(command, dict):
                self._handle_command(command)

    def _handle_command(self, command: dict[str, Any]) -> None:
        if self._parent_lost or self._shutdown_requested:
            return
        operation = command.get("command")
        task_id = str(command.get("task_id", ""))
        if operation == "start" and task_id:
            window = self._window
            if window is None:
                window = _TaskProgressWindow()
                window.cancel_requested.connect(self._send_cancel_event)
                window.task_closing.connect(self._send_closing_event)
                window.task_hidden.connect(self._send_hidden_event)
                window.close_requested.connect(self._application.quit)
                self._window = window
            self._task_windows[task_id] = window
            window._return_to_tasks()
            window.show_task(command)
            QTimer.singleShot(0, lambda identifier=task_id: self._send_shown_event(identifier))
        elif operation == "update" and task_id in self._task_windows:
            self._task_windows[task_id].update_task(command)
        elif operation == "finish" and task_id in self._task_windows:
            self._task_windows[task_id].finish_task(command)
        elif operation == "shutdown":
            self._shutdown_requested = True
            if self._window is not None:
                window = self._window
                window.hide()
            self._task_windows.clear()
            self._application.quit()

    def _check_parent_process(self) -> None:
        if self._parent_process_handle is None or self._kernel32 is None:
            return
        wait_result = self._kernel32.WaitForSingleObject(
            self._parent_process_handle,
            0,
        )
        if wait_result == 0:
            self._handle_parent_disconnected()

    def _handle_parent_disconnected(self) -> None:
        if self._parent_lost or self._shutdown_requested:
            return
        self._parent_lost = True
        self._parent_check_timer.stop()
        self._close_parent_process_handle()
        window = self._window
        if window is None or not window.isVisible():
            self._application.quit()
            return
        window.show_parent_error()

    def _close_parent_process_handle(self) -> None:
        handle = self._parent_process_handle
        if handle is None or self._kernel32 is None:
            return
        self._kernel32.CloseHandle(handle)
        self._parent_process_handle = None

    def _send(self, message: dict[str, object]) -> None:
        if self._socket.state() is QLocalSocket.LocalSocketState.ConnectedState:
            payload = (json.dumps(message, separators=(",", ":")) + "\n").encode(
                "utf-8"
            )
            self._socket.write(payload)
            self._socket.flush()

    def _send_cancel_event(self, task_id: str) -> None:
        self._send({"event": "cancel", "task_id": task_id})

    def _send_closing_event(self, task_id: str) -> None:
        self._send({"event": "closing", "task_id": task_id})

    def _send_shown_event(self, task_id: str) -> None:
        window = self._task_windows.get(task_id)
        if window is not None and window.isVisible():
            self._send({"event": "shown", "task_id": task_id})

    def _send_hidden_event(self, task_id: str) -> None:
        self._send({"event": "hidden", "task_id": task_id})
        self._task_windows.pop(task_id, None)


def _format_bytes(value: int) -> str:
    amount = float(max(0, value))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TiB"


def main() -> int:  # @arch mix-browser.progress-helper-entrypoint entrypoint | en: Runs the standalone progress window process | zh: 运行独立进度窗口进程
    server_name = os.environ.get("RA2AYRMB_PROGRESS_SERVER", "")
    if not server_name:
        return 2
    application = QApplication(sys.argv[:1])
    application.setApplicationName("RA2AYRMB Progress")
    application.setOrganizationName("RA2AYRMB")
    application.setQuitOnLastWindowClosed(False)
    install_translations(
        application,
        os.environ.get("RA2AYRMB_PROGRESS_LANGUAGE", "system"),
    )
    apply_application_style(application)
    socket = QLocalSocket(application)
    try:
        parent_pid = int(
            os.environ.get("RA2AYRMB_PROGRESS_PARENT_PID", "")
        )
    except ValueError:
        parent_pid = None
    helper = _ProgressHelper(application, socket, parent_pid)
    socket.connectToServer(server_name)
    if not socket.waitForConnected(3000):
        return 3
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
