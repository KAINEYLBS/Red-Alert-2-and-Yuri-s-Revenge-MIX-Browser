from __future__ import annotations

import json
import logging
import os
import sys
from enum import Enum
from pathlib import Path
from threading import Event
from typing import Callable
from uuid import uuid4

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QProcess,
    QProcessEnvironment,
    QTimer,
    Signal,
    Qt,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QWidget

from mix_browser.shared.dialog_transition import dialog_transitions_enabled
from mix_browser.shared.task_completion_toast import TaskCompletionToast
from mix_browser.shared.window_fade import (
    WINDOW_FADE_IN_DURATION_MS,
    WINDOW_FADE_IN_EASING,
    WINDOW_FADE_OUT_DURATION_MS,
    WINDOW_FADE_OUT_EASING,
)
from mix_browser.shared.window_overlay import (
    WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY,
    WindowDimOverlay,
    WindowDimOverlayLease,
    acquire_window_dim_overlay,
)


_LOGGER = logging.getLogger(__name__)


class ProgressMode(Enum):
    NONE = "none"
    INDETERMINATE = "indeterminate"
    DETERMINATE = "determinate"


class TaskCancellationToken:
    def __init__(self) -> None:
        self._event = Event()

    def cancel(self) -> None:
        self._event.set()

    def is_cancelled(self) -> bool:
        return self._event.is_set()


# @arch mix-browser.task-progress-controller component | en: Runs shared progress sessions and coordinates dim-layer handoffs with modal dialogs | zh: 管理共享进度会话，并协调与模态对话框之间的遮罩交接
class TaskProgressController(QObject):
    def __init__(self, parent=None, *, language: str = "system") -> None:
        super().__init__(parent)
        self._process = QProcess(self)
        self._process.setProcessChannelMode(
            QProcess.ProcessChannelMode.SeparateChannels
        )
        self._process.started.connect(self._flush_pending_commands)
        self._process.readyReadStandardError.connect(
            self._read_process_error_output
        )
        self._process.errorOccurred.connect(self._handle_process_error)
        self._process.finished.connect(self._handle_process_finished)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(
            QLocalServer.SocketOption.UserAccessOption
        )
        self._server.newConnection.connect(self._accept_helper_connection)
        self._server_name = f"ra2ayrmb-progress-{uuid4().hex}"
        if not self._server.listen(self._server_name):
            raise RuntimeError(
                f"Unable to create the progress helper IPC endpoint: {self._server.errorString()}"
            )
        self._socket: QLocalSocket | None = None
        self._language = language
        self._pending_commands: list[bytes] = []
        self._socket_output_buffer = bytearray()
        self._error_output_buffer = bytearray()
        self._sessions: dict[str, TaskProgressDialog] = {}
        self._task_overlays: dict[str, WindowDimOverlayLease] = {}
        self._task_overlay_owner_keys: dict[str, int] = {}
        self._closing_task_ids: set[str] = set()
        self._task_modal_transition_overlays: dict[
            str,
            tuple[QWidget, WindowDimOverlayLease],
        ] = {}
        self._owner_overlays: dict[
            int,
            tuple[QWidget, WindowDimOverlayLease, set[str]],
        ] = {}
        self._modal_window_overlays: dict[
            int,
            tuple[QWidget, QWidget, WindowDimOverlayLease],
        ] = {}
        self._observed_overlay_windows: set[int] = set()
        self._overlay_event_filter_installed = False
        self._completion_toasts: dict[
            int,
            tuple[QWidget, list[TaskCompletionToast]],
        ] = {}
        self._shutting_down = False

    def start_helper(self) -> None:
        if not self._shutting_down:
            self._ensure_helper_process()

    def acquire_overlay_handoff(
        self,
        owner: QWidget,
    ) -> WindowDimOverlayLease | None:
        """Keep an owner's dim layer alive while a modal flow starts a task."""
        if self._shutting_down:
            return None
        target = owner.window()
        if not target.isVisible():
            return None
        return acquire_window_dim_overlay(target)

    def start(self, session: TaskProgressDialog) -> None:
        if self._shutting_down:
            if session._overlay_handoff is not None:
                session._overlay_handoff.release()
                session._overlay_handoff = None
            session._handle_helper_unavailable()
            return
        if session.task_id in self._sessions:
            return
        self._sessions[session.task_id] = session
        _LOGGER.info(
            "Progress task started: task_id=%s owner_overlay=%s helper_state=%s",
            session.task_id,
            session._use_owner_overlay,
            self._process.state().name,
        )
        animate_transitions = dialog_transitions_enabled()
        self._sync_shared_task_overlays(
            animate_transitions=animate_transitions,
        )
        self._ensure_helper_process()
        self._send(
            {
                "command": "start",
                **session._payload(),
                "position": self._parent_center(session._anchor),
                "animate": animate_transitions,
            }
        )

    def update(self, session: TaskProgressDialog, command: dict[str, object]) -> None:
        if session.task_id not in self._sessions or not session._active:
            return
        self._send(
            {
                "command": "update",
                "task_id": session.task_id,
                **command,
            }
        )

    def finish(
        self,
        session: TaskProgressDialog,
        *,
        message: str | None = None,
        dismiss_delay_ms: int = 0,
    ) -> None:
        if session.task_id not in self._sessions:
            self._delete_session_later(session)
            return
        session._active = False
        self._sync_shared_task_overlays(
            animate_transitions=dialog_transitions_enabled(),
        )
        _LOGGER.info("Progress task finished: task_id=%s", session.task_id)
        self._send(
            {
                "command": "finish",
                "task_id": session.task_id,
                "message": message or "",
                "dismiss_delay_ms": max(0, int(dismiss_delay_ms)),
            }
        )

    def abandon(self, task_id: str) -> None:
        session = self._sessions.get(task_id)
        if session is not None and session._active:
            session._active = False
            self._sync_shared_task_overlays(
                animate_transitions=dialog_transitions_enabled(),
            )
            self._send(
                {
                    "command": "finish",
                    "task_id": task_id,
                    "message": "",
                    "dismiss_delay_ms": 0,
                }
            )

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        for session in tuple(self._sessions.values()):
            session._active = False
        self._sessions.clear()
        for _owner, toasts in tuple(self._completion_toasts.values()):
            for toast in tuple(toasts):
                try:
                    toast.hide()
                    toast.deleteLater()
                except RuntimeError:
                    pass
        self._completion_toasts.clear()
        self._release_all_task_overlays()
        self._release_all_modal_window_overlays()
        if self._process.state() is QProcess.ProcessState.NotRunning:
            self._pending_commands.clear()
            self._close_helper_socket()
            self._server.close()
            QLocalServer.removeServer(self._server_name)
            return
        if (
            self._process.state() is QProcess.ProcessState.Starting
            and not self._process.waitForStarted(2000)
        ):
            self._process.kill()
            self._process.waitForFinished()
            self._pending_commands.clear()
            self._close_helper_socket()
            self._server.close()
            QLocalServer.removeServer(self._server_name)
            return
        self._send({"command": "shutdown"})
        if not self._process.waitForFinished(1500):
            _LOGGER.warning(
                "The progress helper did not stop after shutdown; terminating it."
            )
            self._process.terminate()
            if not self._process.waitForFinished(1000):
                _LOGGER.error(
                    "The progress helper did not stop after termination; killing it."
                )
                self._process.kill()
                self._process.waitForFinished()
        self._close_helper_socket()
        self._server.close()
        QLocalServer.removeServer(self._server_name)

    def _activate_task_overlay(
        self,
        session: TaskProgressDialog,
        *,
        animate_transitions: bool,
    ) -> None:
        anchor = session._anchor
        if anchor is None:
            anchor = QApplication.activeWindow()
        if anchor is None:
            if session._overlay_handoff is not None:
                session._overlay_handoff.release()
                session._overlay_handoff = None
            _LOGGER.warning(
                "Progress task has no owner anchor: task_id=%s",
                session.task_id,
            )
            return
        owner = anchor.window()
        if not owner.isVisible():
            if session._overlay_handoff is not None:
                session._overlay_handoff.release()
                session._overlay_handoff = None
            _LOGGER.warning(
                "Progress task owner is not visible: task_id=%s owner_type=%s",
                session.task_id,
                type(owner).__name__,
            )
            return
        owner_key = id(owner)
        owner_overlay = self._owner_overlays.get(owner_key)
        if owner_overlay is not None and owner_overlay[0] is owner:
            if session._overlay_handoff is not None:
                session._overlay_handoff.release()
                session._overlay_handoff = None
            overlay_lease = owner_overlay[1]
            overlay_lease.keep_visible()
            owner_overlay[2].add(session.task_id)
        else:
            overlay_lease = session._overlay_handoff or acquire_window_dim_overlay(
                owner,
                initial_opacity=0.0 if animate_transitions else 1.0,
            )
            session._overlay_handoff = None
            task_ids = {session.task_id}
            self._owner_overlays[owner_key] = (
                owner,
                overlay_lease,
                task_ids,
            )
            owner.destroyed.connect(
                lambda _object=None, key=owner_key, lease_id=id(overlay_lease): self._forget_owner_overlay(
                    key,
                    lease_id,
                )
            )
        self._closing_task_ids.discard(session.task_id)
        self._task_overlays[session.task_id] = overlay_lease
        self._task_overlay_owner_keys[session.task_id] = owner_key
        if owner.isModal():
            self._acquire_modal_window_overlay(owner)
            modal_owner = self._dialog_overlay_owner(owner)
            if modal_owner is not None and modal_owner is not owner:
                self._task_modal_transition_overlays[
                    session.task_id
                ] = (
                    modal_owner,
                    acquire_window_dim_overlay(modal_owner),
                )
        self._install_overlay_event_filter()
        application = QApplication.instance()
        if application is not None:
            for window in application.topLevelWidgets():
                if window.isVisible():
                    self._handle_top_level_window_show(window)
        _LOGGER.info(
            "Progress task owner dimmed: task_id=%s owner_type=%s",
            session.task_id,
            type(owner).__name__,
        )

    def _sync_shared_task_overlays(
        self,
        *,
        animate_transitions: bool,
    ) -> None:
        active_sessions = tuple(
            session
            for session in self._sessions.values()
            if session._active
        )
        sessions_by_owner: dict[int, list[TaskProgressDialog]] = {}
        for session in active_sessions:
            anchor = session._anchor
            if anchor is None:
                anchor = QApplication.activeWindow()
            if anchor is None:
                continue
            owner = anchor.window()
            sessions_by_owner.setdefault(id(owner), []).append(session)
        desired_task_ids: set[str] = set()
        for owner_sessions in sessions_by_owner.values():
            if all(session._use_owner_overlay for session in owner_sessions):
                desired_task_ids.update(
                    session.task_id for session in owner_sessions
                )
        for task_id in tuple(self._task_overlays):
            if task_id not in desired_task_ids:
                self._release_task_overlay(task_id)
        for session in active_sessions:
            if session.task_id in desired_task_ids:
                if session.task_id not in self._task_overlays:
                    self._activate_task_overlay(
                        session,
                        animate_transitions=animate_transitions,
                    )
                self._fade_in_task_overlay(session.task_id)
            elif session._overlay_handoff is not None:
                session._overlay_handoff.release()
                session._overlay_handoff = None

    def _release_task_overlay(self, task_id: str) -> None:
        self._closing_task_ids.discard(task_id)
        task_overlay_lease = self._task_overlays.pop(task_id, None)
        transition_overlay = self._task_modal_transition_overlays.pop(
            task_id,
            None,
        )
        if transition_overlay is not None:
            transition_overlay[1].release()
        owner_key = self._task_overlay_owner_keys.pop(task_id, None)
        if owner_key is None:
            if task_overlay_lease is not None:
                task_overlay_lease.release()
            self._sync_overlay_event_filter()
            return
        owner_overlay = self._owner_overlays.get(owner_key)
        if owner_overlay is None:
            self._sync_overlay_event_filter()
            return
        _owner, overlay_lease, task_ids = owner_overlay
        task_ids.discard(task_id)
        if task_ids:
            self._sync_overlay_event_filter()
            return
        self._owner_overlays.pop(owner_key, None)
        overlay_lease.release()
        self._sync_overlay_event_filter()

    def _forget_owner_overlay(
        self,
        owner_key: int,
        lease_id: int,
    ) -> None:
        owner_overlay = self._owner_overlays.get(owner_key)
        if owner_overlay is None or id(owner_overlay[1]) != lease_id:
            return
        self._owner_overlays.pop(owner_key, None)
        owner_overlay[1].release()
        for task_id in owner_overlay[2]:
            self._task_overlay_owner_keys.pop(task_id, None)
            self._closing_task_ids.discard(task_id)
        self._sync_overlay_event_filter()

    def _release_all_task_overlays(self) -> None:
        for task_id in tuple(self._task_overlays):
            self._release_task_overlay(task_id)

    def eventFilter(self, watched, event) -> bool:
        if (
            not isinstance(watched, QWidget)
            or not watched.isWindow()
            or isinstance(watched, WindowDimOverlay)
        ):
            return False
        if event.type() == QEvent.Type.Show:
            self._handle_top_level_window_show(watched)
        elif event.type() == QEvent.Type.Hide:
            self._release_modal_window_overlay(watched)
        return False

    def _install_overlay_event_filter(self) -> None:
        application = QApplication.instance()
        if application is not None and not self._overlay_event_filter_installed:
            application.installEventFilter(self)
            self._overlay_event_filter_installed = True

    def _sync_overlay_event_filter(self) -> None:
        if self._task_overlays or self._modal_window_overlays:
            self._install_overlay_event_filter()
            return
        application = QApplication.instance()
        if application is not None and self._overlay_event_filter_installed:
            application.removeEventFilter(self)
            self._overlay_event_filter_installed = False

    def _handle_top_level_window_show(self, window: QWidget) -> None:
        if self._is_ignored_overlay_target(window):
            return
        if window.isModal():
            self._acquire_modal_window_overlay(window)

    @staticmethod
    def _is_ignored_overlay_target(window: QWidget) -> bool:
        if isinstance(window, WindowDimOverlay):
            return True
        return window.windowType() in {
            Qt.WindowType.ToolTip,
            Qt.WindowType.Popup,
            Qt.WindowType.SplashScreen,
            Qt.WindowType.Desktop,
        }

    def _observe_overlay_window(self, window: QWidget) -> None:
        window_key = id(window)
        if window_key in self._observed_overlay_windows:
            return
        self._observed_overlay_windows.add(window_key)
        window.destroyed.connect(
            lambda _object=None, key=window_key: self._handle_overlay_window_destroyed(
                key
            )
        )

    def _handle_overlay_window_destroyed(self, window_key: int) -> None:
        self._observed_overlay_windows.discard(window_key)
        self._release_modal_window_overlay(window_key)

    def _acquire_modal_window_overlay(self, dialog: QWidget) -> None:
        if dialog.property(WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY) is not None:
            return
        owner = self._modal_overlay_owner(dialog)
        if owner is None:
            return
        dialog_key = id(dialog)
        existing = self._modal_window_overlays.get(dialog_key)
        if existing is not None and existing[0] is dialog:
            return
        lease = acquire_window_dim_overlay(owner)
        dialog.setProperty(WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY, id(owner))
        self._modal_window_overlays[dialog_key] = (dialog, owner, lease)
        self._observe_overlay_window(dialog)

    @staticmethod
    def _modal_overlay_owner(dialog: QWidget) -> QWidget | None:
        parent = dialog.parentWidget()
        owner = parent.window() if parent is not None else None
        application = QApplication.instance()
        if (
            owner is dialog
            or owner is None
            or not owner.isVisible()
        ):
            if application is None:
                return None
            active_window = application.activeWindow()
            if active_window is not dialog and not isinstance(
                active_window,
                WindowDimOverlay,
            ):
                owner = active_window
            else:
                owner = next(
                    (
                        window
                        for window in application.topLevelWidgets()
                        if window is not dialog
                        and window.isVisible()
                        and not isinstance(window, WindowDimOverlay)
                    ),
                    None,
                )
        if owner is None or owner is dialog or not owner.isVisible():
            return None
        return owner

    @staticmethod
    def _dialog_overlay_owner(dialog: QWidget) -> QWidget | None:
        owner_key = dialog.property(WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY)
        application = QApplication.instance()
        if application is not None and owner_key is not None:
            try:
                owner_id = int(owner_key)
            except (TypeError, ValueError):
                owner_id = 0
            if owner_id:
                owner = next(
                    (
                        window
                        for window in application.topLevelWidgets()
                        if id(window) == owner_id
                        and window is not dialog
                        and window.isVisible()
                    ),
                    None,
                )
                if owner is not None:
                    return owner
        return TaskProgressController._modal_overlay_owner(dialog)

    def _release_modal_window_overlay(
        self,
        dialog_key: int,
        lease_id: int | None = None,
    ) -> None:
        entry = self._modal_window_overlays.get(dialog_key)
        if entry is None or (
            lease_id is not None and id(entry[2]) != lease_id
        ):
            return
        self._modal_window_overlays.pop(dialog_key, None)
        dialog, owner, lease = entry
        try:
            if dialog.property(WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY) == id(owner):
                dialog.setProperty(WINDOW_DIM_OVERLAY_OWNER_KEY_PROPERTY, None)
        except RuntimeError:
            pass
        lease.release()
        self._sync_overlay_event_filter()

    def _release_all_modal_window_overlays(self) -> None:
        for dialog_key in tuple(self._modal_window_overlays):
            self._release_modal_window_overlay(dialog_key)

    def _show_completion_toast(self, session: TaskProgressDialog) -> None:
        owner = session._completion_toast_owner
        if (
            not session._completion_toast_enabled
            or owner is None
            or not session._completion_message
        ):
            return
        try:
            if not owner.isVisible():
                return
            owner_key = id(owner)
            entry = self._completion_toasts.get(owner_key)
            if entry is None or entry[0] is not owner:
                toasts: list[TaskCompletionToast] = []
                self._completion_toasts[owner_key] = (owner, toasts)
                owner.destroyed.connect(
                    lambda _object=None, key=owner_key, owner_id=id(owner): self._forget_owner_completion_toasts(
                        key,
                        owner_id,
                    )
                )
            else:
                toasts = entry[1]
            toast = TaskCompletionToast(owner)
            toasts.append(toast)
            toast.dismissed.connect(
                lambda key=owner_key, toast_id=id(toast): self._forget_completion_toast(
                    key,
                    toast_id,
                )
            )
            for index, stacked_toast in enumerate(reversed(toasts)):
                stacked_toast.set_stack_index(
                    index,
                    animate=stacked_toast is not toast,
                )
            toast.show_message(
                session._toast_subject,
                session._completion_message,
                kind=session._completion_kind,
            )
        except RuntimeError:
            return

    def _forget_completion_toast(self, owner_key: int, toast_id: int) -> None:
        if self._shutting_down:
            return
        entry = self._completion_toasts.get(owner_key)
        if entry is None:
            return
        owner, toasts = entry
        remaining = [toast for toast in toasts if id(toast) != toast_id]
        if len(remaining) == len(toasts):
            return
        if remaining:
            self._completion_toasts[owner_key] = (owner, remaining)
            if owner.isVisible():
                for index, toast in enumerate(reversed(remaining)):
                    toast.set_stack_index(index)
        else:
            self._completion_toasts.pop(owner_key, None)
        try:
            toast_to_delete = next(
                toast for toast in toasts if id(toast) == toast_id
            )
            toast_to_delete.deleteLater()
        except (RuntimeError, StopIteration):
            pass

    def _forget_owner_completion_toasts(
        self,
        owner_key: int,
        owner_id: int,
    ) -> None:
        entry = self._completion_toasts.get(owner_key)
        if entry is not None and id(entry[0]) == owner_id:
            self._completion_toasts.pop(owner_key, None)

    @staticmethod
    def _delete_session_later(session: TaskProgressDialog) -> None:
        try:
            session.deleteLater()
        except RuntimeError:
            pass

    @staticmethod
    def _parent_center(anchor: QWidget | None) -> dict[str, int] | None:
        if anchor is None:
            return None
        owner = anchor.window()
        if not owner.isVisible():
            return None
        center = owner.mapToGlobal(owner.rect().center())
        return {"x": center.x(), "y": center.y()}

    def _ensure_helper_process(self) -> None:
        if self._process.state() is not QProcess.ProcessState.NotRunning:
            return
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("RA2AYRMB_PROGRESS_LANGUAGE", self._language)
        environment.insert("RA2AYRMB_PROGRESS_SERVER", self._server_name)
        environment.insert(
            "RA2AYRMB_PROGRESS_PARENT_PID",
            str(os.getpid()),
        )
        if getattr(sys, "frozen", False):
            program = sys.executable
            arguments = ["--progress-helper"]
        else:
            program = sys.executable
            if os.name == "nt":
                pythonw = Path(program).with_name("pythonw.exe")
                if pythonw.is_file():
                    program = str(pythonw)
            package_root = Path(__file__).resolve().parents[2]
            current_python_path = environment.value("PYTHONPATH")
            python_path = str(package_root)
            if current_python_path:
                python_path = os.pathsep.join((python_path, current_python_path))
            environment.insert("PYTHONPATH", python_path)
            arguments = ["-m", "mix_browser.shared.progress_helper"]
        environment.insert("PYTHONUNBUFFERED", "1")
        self._process.setProcessEnvironment(environment)
        self._process.setWorkingDirectory(str(Path(__file__).resolve().parents[2]))
        self._process.start(program, arguments)

    def _send(self, command: dict[str, object]) -> None:
        encoded = (json.dumps(command, separators=(",", ":")) + "\n").encode(
            "utf-8"
        )
        if (
            self._socket is not None
            and self._socket.state() is QLocalSocket.LocalSocketState.ConnectedState
        ):
            if self._socket.write(encoded) < 0:
                _LOGGER.warning("Unable to send progress command to helper process.")
            else:
                self._socket.flush()
            return
        self._pending_commands.append(encoded)

    def _flush_pending_commands(self) -> None:
        while (
            self._pending_commands
            and self._socket is not None
            and self._socket.state() is QLocalSocket.LocalSocketState.ConnectedState
        ):
            command = self._pending_commands.pop(0)
            if self._socket.write(command) < 0:
                _LOGGER.warning("Unable to send progress command to helper process.")
                break
            self._socket.flush()

    def _accept_helper_connection(self) -> None:
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                continue
            if self._socket is not None:
                self._close_helper_socket()
            self._socket_output_buffer.clear()
            socket.setParent(self._server)
            socket.readyRead.connect(self._read_process_output)
            socket.disconnected.connect(self._handle_helper_disconnected)
            self._socket = socket
            self._flush_pending_commands()

    def _close_helper_socket(self) -> None:
        socket = self._socket
        self._socket = None
        if socket is None:
            return
        self._socket_output_buffer.clear()
        socket.disconnectFromServer()
        socket.deleteLater()

    def _handle_helper_disconnected(self) -> None:
        socket = self._socket
        if socket is not None and socket.state() is QLocalSocket.LocalSocketState.UnconnectedState:
            self._socket = None
        if not self._shutting_down and self._sessions:
            _LOGGER.warning("The progress helper IPC connection was lost.")
            self._fail_active_sessions()
            self._pending_commands.clear()
            if self._process.state() is not QProcess.ProcessState.NotRunning:
                self._process.terminate()

    def _read_process_error_output(self, *, final: bool = False) -> None:
        self._error_output_buffer.extend(
            self._process.readAllStandardError().data()
        )
        while b"\n" in self._error_output_buffer:
            line, _, remainder = self._error_output_buffer.partition(b"\n")
            self._error_output_buffer = bytearray(remainder)
            message = line.decode("utf-8", errors="replace").rstrip()
            if message:
                _LOGGER.warning("Progress helper stderr: %s", message)
        if final and self._error_output_buffer:
            message = self._error_output_buffer.decode(
                "utf-8", errors="replace"
            ).rstrip()
            self._error_output_buffer.clear()
            if message:
                _LOGGER.warning("Progress helper stderr: %s", message)

    def _read_process_output(self) -> None:
        socket = self._socket
        if socket is None:
            return
        self._socket_output_buffer.extend(socket.readAll().data())
        while b"\n" in self._socket_output_buffer:
            line, _, remainder = self._socket_output_buffer.partition(b"\n")
            self._socket_output_buffer = bytearray(remainder)
            try:
                message = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                _LOGGER.warning("The progress helper sent an invalid message.")
                continue
            if not isinstance(message, dict):
                continue
            task_id = str(message.get("task_id", ""))
            session = self._sessions.get(task_id)
            event = message.get("event")
            if event == "cancel" and session is not None:
                session._request_cancel()
            elif event == "shown" and session is not None:
                _LOGGER.info("Progress window shown: task_id=%s", task_id)
                session._handle_helper_shown()
            elif event == "closing" and session is not None:
                self._begin_task_overlay_fade_out(task_id)
            elif event == "hidden":
                _LOGGER.info(
                    "Progress window hidden: task_id=%s session_known=%s",
                    task_id,
                    session is not None,
                )
                if session is not None:
                    had_overlay = task_id in self._task_overlays
                    if had_overlay and dialog_transitions_enabled():
                        self._release_task_overlay(task_id)
                    self._show_completion_toast(session)
                    session._handle_helper_hidden()
                    if had_overlay and not self._shutting_down:
                        QTimer.singleShot(
                            0,
                            lambda key=task_id, task=session: self._finalize_hidden_session(
                                key,
                                task,
                            ),
                        )
                    else:
                        self._finalize_hidden_session(task_id, session)
                else:
                    self._release_task_overlay(task_id)
                    self._sessions.pop(task_id, None)

    def _finalize_hidden_session(
        self,
        task_id: str,
        session: TaskProgressDialog,
    ) -> None:
        self._release_task_overlay(task_id)
        if self._sessions.get(task_id) is session:
            self._sessions.pop(task_id, None)
        self._delete_session_later(session)

    def _fade_in_task_overlay(self, task_id: str) -> None:
        lease = self._task_overlays.get(task_id)
        if lease is None:
            return
        try:
            overlay = lease.exclusive_overlay()
        except RuntimeError:
            return
        if overlay is None:
            return
        try:
            if overlay.dim_opacity() >= 1.0:
                return
            overlay.animate_dim_opacity(
                1.0,
                duration_ms=WINDOW_FADE_IN_DURATION_MS,
                easing_curve=WINDOW_FADE_IN_EASING,
            )
        except RuntimeError:
            pass

    def _begin_task_overlay_fade_out(self, task_id: str) -> None:
        self._closing_task_ids.add(task_id)
        owner_key = self._task_overlay_owner_keys.get(task_id)
        if owner_key is None:
            return
        owner_overlay = self._owner_overlays.get(owner_key)
        if owner_overlay is None:
            return
        _owner, lease, task_ids = owner_overlay
        if not task_ids <= self._closing_task_ids:
            return
        try:
            overlay = lease.request_fade_out()
        except RuntimeError:
            return
        if overlay is None:
            return
        try:
            overlay.animate_dim_opacity(
                0.0,
                duration_ms=WINDOW_FADE_OUT_DURATION_MS,
                easing_curve=WINDOW_FADE_OUT_EASING,
            )
        except RuntimeError:
            pass

    def _handle_process_error(self, error: QProcess.ProcessError) -> None:
        _LOGGER.warning(
            "The progress helper process failed (%s): %s",
            error.name,
            self._process.errorString(),
        )
        if error is QProcess.ProcessError.FailedToStart:
            self._fail_active_sessions()
            self._pending_commands.clear()

    def _handle_process_finished(self, exit_code: int, _exit_status) -> None:
        self._read_process_error_output(final=True)
        if exit_code != 0:
            _LOGGER.warning(
                "The progress helper process exited with code %s.", exit_code
            )
        self._fail_active_sessions()
        self._pending_commands.clear()
        self._close_helper_socket()

    def _fail_active_sessions(self) -> None:
        for task_id, session in tuple(self._sessions.items()):
            session._handle_helper_unavailable()
        self._sync_shared_task_overlays(
            animate_transitions=dialog_transitions_enabled(),
        )
        for task_id, session in tuple(self._sessions.items()):
            if task_id in self._task_overlays and not self._shutting_down:
                QTimer.singleShot(
                    0,
                    lambda key=task_id, task=session: self._finalize_hidden_session(
                        key,
                        task,
                    ),
                )
            else:
                self._finalize_hidden_session(task_id, session)


# @arch mix-browser.task-progress-dialog component | en: Sends a task's progress and cancellation state to the shared UI helper process | zh: 将单项任务的进度与取消状态发送到共享 UI 辅助进程
class TaskProgressDialog(QObject):
    shown = Signal()
    hidden = Signal()
    helper_unavailable = Signal()

    def __init__(
        self,
        controller: TaskProgressController,
        title: str,
        message: str,
        *,
        toast_subject: str,
        mode: ProgressMode,
        cancel_callback: Callable[[], None],
        cancelable: bool = True,
        use_owner_overlay: bool = True,
        overlay_handoff: WindowDimOverlayLease | None = None,
        total: int | None = None,
        owner: QWidget | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent if isinstance(parent, QObject) else None)
        if mode is ProgressMode.DETERMINATE:
            if total is None or total <= 0:
                raise ValueError("Determinate progress requires a positive total.")
        elif total is not None:
            raise ValueError("Only determinate progress may declare a total.")
        self._controller = controller
        self._anchor = (
            owner
            if isinstance(owner, QWidget)
            else parent if isinstance(parent, QWidget) else None
        )
        self._title = title
        # The toast names the task subject without the progress title's tense.
        self._toast_subject = toast_subject
        self._message = message
        self._mode = mode
        self._total = total
        self._cancel_callback = cancel_callback
        self._cancelable = cancelable
        self._use_owner_overlay = use_owner_overlay
        self._overlay_handoff = overlay_handoff
        self._active = False
        self._finished = False
        self._cancellation_requested = False
        self._completion_toast_enabled = False
        self._completion_message = ""
        self._completion_kind = "success"
        self._completion_toast_owner: QWidget | None = None
        self.task_id = uuid4().hex
        self.destroyed.connect(
            lambda _object=None, task_id=self.task_id: controller.abandon(task_id)
        )
        self.destroyed.connect(self._release_overlay_handoff)

    def _release_overlay_handoff(self, *_args) -> None:
        if self._overlay_handoff is not None:
            self._overlay_handoff.release()
            self._overlay_handoff = None

    @property
    def mode(self) -> ProgressMode:
        return self._mode

    @property
    def total(self) -> int | None:
        return self._total

    def open(self) -> None:
        self.show()

    def show(self) -> None:
        if self._active or self._finished:
            return
        self._active = True
        self._controller.start(self)

    def set_mode(self, mode: ProgressMode, total: int | None = None) -> None:
        if mode is ProgressMode.DETERMINATE:
            if total is None or total <= 0:
                raise ValueError("Determinate progress requires a positive total.")
        elif total is not None:
            raise ValueError("Only determinate progress may declare a total.")
        self._mode = mode
        self._total = total
        self._controller.update(
            self,
            {
                "mode": mode.value,
                "total": total,
                "completed": 0,
            },
        )

    def set_title(self, title: str) -> None:
        self._title = title
        self._controller.update(self, {"title": title})

    def set_progress(self, completed: int, total: int, detail: str | None = None) -> None:
        if self._mode is not ProgressMode.DETERMINATE:
            raise ValueError("Only determinate tasks accept numeric updates.")
        if self._total != total:
            raise ValueError("Progress total must match the declared total.")
        if not 0 <= completed <= total:
            raise ValueError("Progress must be within the declared total.")
        command: dict[str, object] = {"completed": completed}
        if detail is not None:
            command["detail"] = detail
        self._controller.update(self, command)

    def set_message(self, message: str) -> None:
        self._message = message
        self._controller.update(self, {"message": message})

    def finish(
        self,
        message: str | None = None,
        *,
        completion_kind: str = "success",
        show_toast: bool = True,
        dismiss_delay_ms: int | None = None,
    ) -> None:
        if self._finished:
            return
        self._finished = True
        completion_message = message or QCoreApplication.translate(
            "TaskProgressDialog",
            "Completed.",
        )
        self._message = completion_message
        self._completion_message = completion_message
        self._completion_kind = (
            completion_kind
            if completion_kind in {"error", "warning", "success", "info"}
            else "info"
        )
        self._completion_toast_owner = (
            self._visible_owner_window() if show_toast else None
        )
        self._completion_toast_enabled = self._completion_toast_owner is not None
        if dismiss_delay_ms is None:
            delay = 0
        else:
            delay = max(0, int(dismiss_delay_ms))
        self._controller.finish(
            self,
            message=completion_message,
            dismiss_delay_ms=delay,
        )

    def _visible_owner_window(self) -> QWidget | None:
        if self._anchor is None:
            return None
        try:
            owner = self._anchor.window()
            return owner if owner.isVisible() else None
        except RuntimeError:
            return None

    def _payload(self) -> dict[str, object]:
        return {
            "task_id": self.task_id,
            "title": self._title,
            "message": self._message,
            "mode": self._mode.value,
            "total": self._total,
            "completed": 0,
            "cancelable": self._cancelable,
        }

    def _request_cancel(self) -> None:
        if not self._cancelable or self._finished or self._cancellation_requested:
            return
        self._cancellation_requested = True
        self._cancelable = False
        self._message = QCoreApplication.translate(
            "TaskProgressDialog",
            "Cancellation requested. Waiting for the current operation to stop safely...",
        )
        self._controller.update(
            self,
            {
                "cancelable": False,
                "message": self._message,
                "cancelling": True,
            },
        )
        try:
            self._cancel_callback()
        except Exception:
            _LOGGER.exception("The progress cancellation callback failed.")

    def _handle_helper_unavailable(self) -> None:
        if self._finished:
            self.helper_unavailable.emit()
            return
        if not self._active:
            return
        self._active = False
        if self._cancelable and not self._cancellation_requested:
            self._cancellation_requested = True
            try:
                self._cancel_callback()
            except Exception:
                _LOGGER.exception("The progress cancellation callback failed.")
        self._finished = True
        self.helper_unavailable.emit()

    def _handle_helper_shown(self) -> None:
        if self._active and not self._finished:
            self.shown.emit()

    def _handle_helper_hidden(self) -> None:
        self._active = False
        self.hidden.emit()


def _format_bytes(value: int) -> str:
    amount = float(max(0, value))
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TiB"
