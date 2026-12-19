from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QStyle,
    QVBoxLayout,
    QWidget,
)

from mix_browser.shared.application_identity import APPLICATION_DISPLAY_NAME
from mix_browser.shared.button_style import (
    ApplicationPushButton as QPushButton,
    configure_dialog_button,
)
from mix_browser.shared.cached_shadow import CachedShadowSurface
from mix_browser.shared.contrast_close_button import ContrastCloseButton
from mix_browser.shared.window_chrome import (
    APPLICATION_DIALOG_CHROME_PROPERTY,
    APPLICATION_DIALOG_CHROME_INSTALLED_PROPERTY,
    ApplicationDialog as QDialog,
    FramelessTitleBar,
)


# @arch mix-browser.yes-no-question-dialog component | en: Presents an asynchronous or blocking question in the shared frameless dialog style. | zh: 使用统一无边框弹窗样式呈现可异步或阻塞式的确认问题。
class YesNoQuestionDialog(QDialog):
    def __init__(
        self,
        title: str,
        message: str,
        *,
        parent: QWidget,
        yes_text: str,
        no_text: str,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("yesNoQuestionDialog")
        self.setProperty(APPLICATION_DIALOG_CHROME_PROPERTY, True)
        self.setProperty(APPLICATION_DIALOG_CHROME_INSTALLED_PROPERTY, True)
        display_title = f"{title} - {APPLICATION_DISPLAY_NAME}"
        self.setWindowTitle(display_title)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        )
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(410)
        self.setMaximumWidth(600)
        self.setMinimumHeight(150)

        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        shadow_host = CachedShadowSurface(
            self,
            content_margins=(12, 12, 12, 12),
            panel_inset=12,
            panel_radius=9,
            blur_radius=20,
            color=QColor(0, 0, 0, 45),
            offset=(0, 4),
            resize_delay_ms=70,
        )
        outer_layout.addWidget(shadow_host)

        surface = QFrame()
        surface.setObjectName("messageDialogSurface")
        surface.setProperty("windowOverlayCornerRadius", 9)
        shadow_host.set_content_widget(surface)

        surface_layout = QVBoxLayout(surface)
        surface_layout.setContentsMargins(1, 1, 1, 10)
        surface_layout.setSpacing(0)

        title_bar = FramelessTitleBar(surface)
        title_bar.setObjectName("messageDialogTitleBar")
        title_bar.setFixedHeight(36)
        title_layout = QHBoxLayout(title_bar)
        title_layout.setContentsMargins(12, 0, 7, 0)
        title_layout.setSpacing(8)
        title_label = QLabel(display_title, title_bar)
        title_label.setObjectName("messageDialogTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        title_label.setToolTip(display_title)
        title_label.setAccessibleName(display_title)
        title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title_layout.addWidget(title_label, 1)

        close_button = ContrastCloseButton(title_bar)
        close_button.setObjectName("messageDialogCloseButton")
        close_button.setToolTip(self.tr("Close"))
        close_button.setAccessibleName(self.tr("Close dialog"))
        close_button.setFixedSize(24, 24)
        close_button.clicked.connect(self.reject)
        title_layout.addWidget(close_button)
        surface_layout.addWidget(title_bar)

        body = QWidget(surface)
        body.setObjectName("messageDialogBody")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(18, 20, 18, 18)
        body_layout.setSpacing(16)
        icon_label = QLabel(body)
        icon_label.setObjectName("messageDialogIcon")
        icon_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        icon_label.setFixedSize(44, 48)
        icon_label.setPixmap(
            self.style()
            .standardIcon(QStyle.StandardPixmap.SP_MessageBoxQuestion)
            .pixmap(QSize(40, 40))
        )
        body_layout.addWidget(icon_label)

        self._message_label = QLabel(message, body)
        self._message_label.setObjectName("messageDialogText")
        self._message_label.setTextFormat(Qt.TextFormat.PlainText)
        self._message_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self._message_label.setWordWrap(True)
        body_layout.addWidget(self._message_label, 1)
        surface_layout.addWidget(body, 1)

        buttons_layout = QHBoxLayout()
        buttons_layout.setContentsMargins(18, 0, 18, 0)
        buttons_layout.setSpacing(8)
        buttons_layout.addStretch(1)
        self.yes_button = self._create_button(
            yes_text,
            "accept",
            buttons_layout,
        )
        self.no_button = self._create_button(
            no_text,
            "reject",
            buttons_layout,
        )
        surface_layout.addLayout(buttons_layout)
        self.no_button.setDefault(True)
        self.no_button.setAutoDefault(True)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_message(self, message: str) -> None:
        self._message_label.setText(message)
        self._message_label.updateGeometry()
        self.adjustSize()

    def _create_button(
        self,
        text: str,
        role: str,
        layout: QHBoxLayout,
    ) -> QPushButton:
        button = QPushButton(text, self)
        configure_dialog_button(button, role)
        button.clicked.connect(
            self.accept if role == "accept" else self.reject
        )
        layout.addWidget(button)
        return button
