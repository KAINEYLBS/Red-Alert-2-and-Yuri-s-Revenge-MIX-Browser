from __future__ import annotations

import logging
import os
import sys
import threading
import traceback
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import RLock
from types import TracebackType

from PySide6.QtCore import (
    QMessageLogContext,
    QSettings,
    QtMsgType,
    qInstallMessageHandler,
)
from PySide6.QtGui import QOpenGLContext
from shiboken6 import getCppPointer

from mix_browser.shared.application_settings import user_data_directory
from mix_browser.shared.user_preferences import UserPreferenceSettings


_LOGGER = logging.getLogger("mix_browser")
_LOGGING_CONFIGURED = False
_QT_MESSAGE_HANDLER_INSTALLED = False
_PREVIOUS_EXCEPTION_HOOK = None
_LOGGING_ENABLED_KEY = "logging/enabled"
_LOG_CATEGORY_SETTINGS_PREFIX = "logging/categories"
_QT_MESSAGE_DIAGNOSTIC_CONTEXT = threading.local()
_OPENGL_DIAGNOSTIC_LOCK = RLock()
_OPENGL_DIAGNOSTIC_RESOURCES: dict[str, str] = {}
_OPENGL_DIAGNOSTIC_RESOURCE_LIMIT = 128


# @arch mix-browser.log-category model | en: Defines one independently controlled application log category | zh: 定义一个可独立控制的应用日志类别
@dataclass(frozen=True, slots=True)
class LogCategory:
    key: str
    label: str
    logger_prefixes: tuple[str, ...] = ()
    enabled_by_default: bool = True


# @arch mix-browser.qt-opengl-resource-diagnostics utility | en: Adds bounded ownership and call-stack details to OpenGL texture warnings | zh: 为 OpenGL 纹理警告补充有界的资源归属与调用栈信息
class QtOpenGLResourceDiagnostics:
    """Collect short-lived ownership details for rare Qt OpenGL warnings."""

    @staticmethod
    def object_address(value: object | None) -> str:
        if value is None:
            return "none"
        try:
            pointers = getCppPointer(value)
            if pointers:
                return f"0x{int(pointers[0]):x}"
        except Exception:
            pass
        return f"unavailable (python=0x{id(value):x})"

    @classmethod
    def register_resource(cls, resource_key: str, details: str) -> None:
        if not is_logging_category_enabled("opengl_diagnostics"):
            return
        with _OPENGL_DIAGNOSTIC_LOCK:
            _OPENGL_DIAGNOSTIC_RESOURCES.pop(resource_key, None)
            if len(_OPENGL_DIAGNOSTIC_RESOURCES) >= _OPENGL_DIAGNOSTIC_RESOURCE_LIMIT:
                oldest_key = next(iter(_OPENGL_DIAGNOSTIC_RESOURCES))
                _OPENGL_DIAGNOSTIC_RESOURCES.pop(oldest_key, None)
            _OPENGL_DIAGNOSTIC_RESOURCES[resource_key] = details

    @classmethod
    def update_resource(cls, resource_key: str, details: str) -> None:
        cls.register_resource(resource_key, details)

    @classmethod
    def unregister_resource(cls, resource_key: str) -> None:
        with _OPENGL_DIAGNOSTIC_LOCK:
            _OPENGL_DIAGNOSTIC_RESOURCES.pop(resource_key, None)

    @classmethod
    def resource_snapshot(cls) -> tuple[int, tuple[tuple[str, str], ...]]:
        if not is_logging_category_enabled("opengl_diagnostics"):
            return 0, ()
        with _OPENGL_DIAGNOSTIC_LOCK:
            resources = tuple(_OPENGL_DIAGNOSTIC_RESOURCES.items())
        return len(resources), resources[-32:]

    @classmethod
    def current_message_context(cls) -> str | None:
        return getattr(_QT_MESSAGE_DIAGNOSTIC_CONTEXT, "details", None)

    @classmethod
    @contextmanager
    def message_context(cls, details: str) -> Iterator[None]:
        previous = cls.current_message_context()
        _QT_MESSAGE_DIAGNOSTIC_CONTEXT.details = details
        try:
            yield
        finally:
            if previous is None:
                try:
                    del _QT_MESSAGE_DIAGNOSTIC_CONTEXT.details
                except AttributeError:
                    pass
            else:
                _QT_MESSAGE_DIAGNOSTIC_CONTEXT.details = previous


LOG_CATEGORIES = (
    LogCategory("application", "Application and Qt"),
    LogCategory(
        "vlc_playback",
        "VLC media playback",
        ("mix_browser.features.browser.vlc_video_player",),
    ),
    LogCategory(
        "voxel_rendering",
        "Voxel preview rendering",
        ("mix_browser.features.browser.voxel_renderer",),
    ),
    LogCategory(
        "opengl_diagnostics",
        "OpenGL texture diagnostics",
        enabled_by_default=False,
    ),
    LogCategory(
        "dim_overlay",
        "Dim overlay",
        ("mix_browser.shared.window_overlay",),
    ),
    LogCategory(
        "progress",
        "Progress windows",
        ("mix_browser.shared.task_progress_dialog",),
    ),
    LogCategory(
        "window_chrome",
        "Window appearance",
        ("mix_browser.shared.window_chrome",),
    ),
)

_LOG_CATEGORY_PREFIXES = tuple(
    sorted(
        (
            (prefix, category.key)
            for category in LOG_CATEGORIES
            for prefix in category.logger_prefixes
        ),
        key=lambda item: len(item[0]),
        reverse=True,
    )
)
_LOG_SETTINGS_LOCK = RLock()
_LOGGING_ENABLED = False
_ENABLED_LOG_CATEGORIES = {
    category.key: category.enabled_by_default for category in LOG_CATEGORIES
}


def application_log_path() -> Path:  # @arch mix-browser.application-log-path utility | en: Returns the application log file path | zh: 返回应用日志文件路径
    return user_data_directory() / "logs" / "application.log"


# @arch mix-browser.application-log-filter utility | en: Filters log records by the user's application-wide logging preferences | zh: 按用户的应用级日志首选项筛选日志记录
class _ApplicationLogFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno >= logging.WARNING:
            return True
        with _LOG_SETTINGS_LOCK:
            if not _LOGGING_ENABLED:
                return False
            enabled_categories = _ENABLED_LOG_CATEGORIES

        category = _category_for_logger(record.name)
        return enabled_categories.get(category, True)


def _category_for_logger(logger_name: str) -> str:
    for prefix, category in _LOG_CATEGORY_PREFIXES:
        if logger_name == prefix or logger_name.startswith(f"{prefix}."):
            return category
    return "application"


# @arch mix-browser.logging-category-enabled utility | en: Reports whether a logging category is active for the current process | zh: 返回当前进程中日志类别是否已启用
def is_logging_category_enabled(category_key: str) -> bool:
    with _LOG_SETTINGS_LOCK:
        return bool(
            _LOGGING_ENABLED
            and _ENABLED_LOG_CATEGORIES.get(category_key, False)
        )


def _preference_default(
    settings: QSettings | UserPreferenceSettings,
    key: str,
    fallback: bool,
) -> bool:
    registry = getattr(settings, "registry", None)
    definition = registry.get(key) if registry is not None else None
    if definition is None:
        return fallback
    return bool(definition.default)


# @arch mix-browser.load-application-logging-preferences utility | en: Reads persisted application logging switches and category settings | zh: 读取持久保存的应用日志总开关与类别设置
def load_application_logging_preferences(
    settings: QSettings | UserPreferenceSettings,
) -> tuple[bool, dict[str, bool]]:
    enabled = settings.value(
        _LOGGING_ENABLED_KEY,
        _preference_default(settings, _LOGGING_ENABLED_KEY, False),
        type=bool,
    )
    categories = {
        category.key: settings.value(
            f"{_LOG_CATEGORY_SETTINGS_PREFIX}/{category.key}",
            _preference_default(
                settings,
                f"{_LOG_CATEGORY_SETTINGS_PREFIX}/{category.key}",
                category.enabled_by_default,
            ),
            type=bool,
        )
        for category in LOG_CATEGORIES
    }
    return enabled, categories


# @arch mix-browser.set-application-logging-preferences utility | en: Persists and immediately applies the application-wide logging switches | zh: 持久保存并立即应用应用级日志开关
def set_application_logging_preferences(
    enabled: bool,
    categories: Mapping[str, bool],
    *,
    settings: QSettings | UserPreferenceSettings | None = None,
    developer_mode: bool = False,
) -> None:
    global _LOGGING_ENABLED, _ENABLED_LOG_CATEGORIES
    category_values = {
        category.key: bool(
            True
            if developer_mode and category.key == "application"
            else categories.get(
                category.key,
                _preference_default(
                    settings,
                    f"{_LOG_CATEGORY_SETTINGS_PREFIX}/{category.key}",
                    category.enabled_by_default,
                )
                if settings is not None
                else category.enabled_by_default,
            )
        )
        for category in LOG_CATEGORIES
    }
    with _LOG_SETTINGS_LOCK:
        _LOGGING_ENABLED = bool(enabled or developer_mode)
        _ENABLED_LOG_CATEGORIES = category_values
    if settings is not None:
        if not developer_mode:
            if isinstance(settings, UserPreferenceSettings):
                settings.set_preference(_LOGGING_ENABLED_KEY, bool(enabled))
            else:
                settings.setValue(_LOGGING_ENABLED_KEY, bool(enabled))
        for category in LOG_CATEGORIES:
            if developer_mode and category.key == "application":
                continue
            key = f"{_LOG_CATEGORY_SETTINGS_PREFIX}/{category.key}"
            value = category_values[category.key]
            if isinstance(settings, UserPreferenceSettings):
                settings.set_preference(key, value)
            else:
                settings.setValue(key, value)


# @arch mix-browser.configure-application-logging utility | en: Configures preference-filtered application logs in a rotating user log | zh: 将按首选项筛选的应用日志写入轮转用户日志
def configure_application_logging(
    settings: QSettings | UserPreferenceSettings | None = None,
    *,
    developer_mode: bool = False,
) -> Path:
    global _LOGGING_CONFIGURED, _PREVIOUS_EXCEPTION_HOOK
    log_path = application_log_path()
    if settings is not None:
        enabled, categories = load_application_logging_preferences(settings)
        set_application_logging_preferences(
            enabled,
            categories,
            developer_mode=developer_mode,
        )
    elif developer_mode:
        set_application_logging_preferences(
            False,
            {},
            developer_mode=True,
        )
    if not _LOGGING_CONFIGURED:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            log_path,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
            delay=True,
        )
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s [%(name)s] %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        handler.addFilter(_ApplicationLogFilter())
        _LOGGER.addHandler(handler)
        _LOGGER.setLevel(logging.INFO)
        _LOGGER.propagate = False
        if sys.excepthook is not _log_uncaught_exception:
            _PREVIOUS_EXCEPTION_HOOK = sys.excepthook
            sys.excepthook = _log_uncaught_exception
        _LOGGING_CONFIGURED = True
        _LOGGER.info(
            "Application logging initialized: %s (pid=%s executable=%r argv0=%r)",
            log_path,
            os.getpid(),
            sys.executable,
            sys.argv[0] if sys.argv else "",
        )
    return log_path


def _log_uncaught_exception(
    exception_type: type[BaseException],
    exception: BaseException,
    traceback: TracebackType | None,
) -> None:
    _LOGGER.critical(
        "Uncaught Python exception",
        exc_info=(exception_type, exception, traceback),
    )
    previous_hook = _PREVIOUS_EXCEPTION_HOOK
    if previous_hook is not None and previous_hook is not _log_uncaught_exception:
        previous_hook(exception_type, exception, traceback)


# @arch mix-browser.install-qt-message-logging adapter | en: Saves Qt warnings and errors alongside application logs | zh: 将 Qt 警告和错误写入应用日志
def install_qt_message_logging() -> None:
    global _QT_MESSAGE_HANDLER_INSTALLED
    if _QT_MESSAGE_HANDLER_INSTALLED:
        return
    qInstallMessageHandler(_log_qt_message)
    _QT_MESSAGE_HANDLER_INSTALLED = True


def _log_qt_message(
    message_type: QtMsgType,
    context: QMessageLogContext,
    message: str,
) -> None:
    if message_type == QtMsgType.QtWarningMsg:
        level = logging.WARNING
    elif message_type == QtMsgType.QtCriticalMsg:
        level = logging.ERROR
    elif message_type == QtMsgType.QtFatalMsg:
        level = logging.CRITICAL
    else:
        return

    category = context.category or "default"
    location = ""
    if context.file:
        function = f" {context.function}" if context.function else ""
        location = f" ({Path(context.file).name}:{context.line}{function})"
    if (
        "QOpenGLTexturePrivate::destroy()" in message
        and is_logging_category_enabled("opengl_diagnostics")
    ):
        try:
            current_context = QOpenGLContext.currentContext()
            current_context_address = QtOpenGLResourceDiagnostics.object_address(
                current_context
            )
            current_share_group_address = (
                QtOpenGLResourceDiagnostics.object_address(
                    current_context.shareGroup()
                )
                if current_context is not None
                else "none"
            )
        except Exception as error:
            current_context_address = (
                f"unavailable ({type(error).__name__}: {error})"
            )
            current_share_group_address = current_context_address
        try:
            python_stack = "".join(traceback.format_stack(limit=24)).rstrip()
        except Exception as error:
            python_stack = f"unavailable ({type(error).__name__}: {error})"
        resource_count, resources = QtOpenGLResourceDiagnostics.resource_snapshot()
        resource_lines = [
            f"  {resource_key}: {details}"
            for resource_key, details in resources
        ]
        if resource_count > len(resources):
            resource_lines.append(
                f"  ... {resource_count - len(resources)} more tracked resources"
            )
        if not resource_lines:
            resource_lines.append("  <none>")
        diagnostic_details = (
            "OpenGL texture warning diagnostics: "
            f"pid={os.getpid()} thread={threading.get_ident()} "
            f"executable={sys.executable!r} "
            f"argv0={(sys.argv[0] if sys.argv else '')!r} "
            f"current_context={current_context_address} "
            f"current_share_group={current_share_group_address}\n"
            "Active resource operation: "
            f"{QtOpenGLResourceDiagnostics.current_message_context() or '<none>'}\n"
            f"Tracked application OpenGL resources ({resource_count}):\n"
            + "\n".join(resource_lines)
            + "\nPython call stack at Qt warning:\n"
            + (python_stack or "<unavailable>")
        )
        message = f"{message}\n{diagnostic_details}"
    _LOGGER.log(level, "Qt[%s]%s %s", category, location, message)
