from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtGui import QColor, QCursor, QHelpEvent, QPalette
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractItemView,
    QApplication,
    QHeaderView,
    QStyledItemDelegate,
    QTableView,
    QToolButton,
    QToolTip,
    QTreeView,
    QWidget,
)

from mix_browser.shared.button_style import (
    POPUP_TOOL_BUTTON_ARROW_SIZE,
    POPUP_TOOL_BUTTON_MENU_AREA_WIDTH,
    POPUP_TOOL_BUTTON_TEXT_ARROW_GAP,
    POPUP_TOOL_BUTTON_TEXT_LEFT_PADDING,
)
from mix_browser.shared.semantic_colors import (
    base_status_color,
    color_with_text_contrast,
    refresh_semantic_status_style,
)
from mix_browser.shared.scrollbar import (
    configure_standard_wheel_scrollbar,
    install_shape_aware_scrollbars,
)
from mix_browser.shared.popup_controls import (
    ROUNDED_COMBO_BOX_DROPDOWN_WIDTH,
    ROUNDED_COMBO_BOX_TEXT_EDGE_GAP,
    ROUNDED_MENU_DISABLED_TEXT_COLOR,
    ROUNDED_MENU_ITEM_LEFT_PADDING,
    ROUNDED_MENU_SELECTED_TEXT_COLOR,
    ROUNDED_MENU_TEXT_COLOR,
    install_rounded_context_menus,
)
from mix_browser.shared.table_row_delegate import ApplicationTableRowDelegate
from mix_browser.shared.table_style import (
    TABLE_ALTERNATE_BACKGROUND_COLOR,
    TABLE_BACKGROUND_COLOR,
    TABLE_GRIDLINE_COLOR,
    TABLE_HEADER_BACKGROUND_COLOR,
    TABLE_HEADER_BOTTOM_BORDER_COLOR,
    TABLE_HEADER_HORIZONTAL_PADDING,
    TABLE_HEADER_RIGHT_BORDER_COLOR,
    TABLE_HEADER_TEXT_COLOR,
    TABLE_HEADER_VERTICAL_PADDING,
    TABLE_ITEM_HORIZONTAL_PADDING,
    TABLE_ITEM_VERTICAL_PADDING,
    TABLE_ROW_HEIGHT,
    TABLE_SELECTION_BACKGROUND_COLOR,
    TABLE_SELECTION_TEXT_COLOR,
    TABLE_TEXT_COLOR,
)
from mix_browser.shared.window_chrome import install_application_dialog_chrome


BROWSER_TOOLBAR_CONTROL_HEIGHT = 28
DEFAULT_WORKSPACE_PANEL_BACKGROUND_COLOR = "#eaeaea"


_APPLICATION_WIDGET_POLICY_PROPERTY = "_ra2ayrmbWidgetInteractionPolicyInstalled"
_TABLE_HEADER_FILL_ENABLED_PROPERTY = "_ra2ayrmbTableHeaderFillEnabled"
_TABLE_VIEWPORT_POLICY_PROPERTY = "_ra2ayrmbTableViewportPolicyInstalled"
_TABLE_VIEW_POLICY_PROPERTY = "_ra2ayrmbTableViewPolicyApplied"
_TABLE_HEADER_FILL_PENDING_PROPERTY = "_ra2ayrmbHeaderFillPending"
_TABLE_FIT_CELL_WIDGET_COLUMNS_PROPERTY = "_ra2ayrmbFitCellWidgetColumns"
_CHECKBOX_CHECK_ICON = (
    Path(__file__).resolve().parents[1] / "data" / "icons" / "check-white.svg"
).as_posix()
_CHECKBOX_INDETERMINATE_ICON = (
    Path(__file__).resolve().parents[1] / "data" / "icons" / "minus-white.svg"
).as_posix()
_MENU_CHECK_ICON = (
    Path(__file__).resolve().parents[1] / "data" / "icons" / "check.svg"
).as_posix()
_COMBO_DOWN_ARROW = (
    Path(__file__).resolve().parents[1] / "data" / "icons" / "chevron-down.svg"
).as_posix()


# @arch mix-browser.set-table-header-fill utility | en: Sets whether one table view follows the application column-fill policy | zh: 设置单个表格视图是否遵循应用级列宽填充策略
def set_table_header_fill_enabled(
    view: QTableView | QTreeView,
    enabled: bool,
) -> None:
    view.setProperty(_TABLE_HEADER_FILL_ENABLED_PROPERTY, bool(enabled))
    view.horizontalHeader().setSectionResizeMode(
        QHeaderView.ResizeMode.Interactive
        if enabled
        else QHeaderView.ResizeMode.Fixed
    )


# @arch mix-browser.application-widget-interaction-policy utility | en: Applies shared pixel scrolling, scrollbars, table, tree, and semantic status behavior to application widgets | zh: 为应用控件统一应用像素滚动、滚动条、表格、树形视图及语义状态策略
class _ApplicationWidgetInteractionPolicy(QObject):
    def eventFilter(self, watched, event) -> bool:
        if (
            isinstance(watched, QWidget)
            and event.type()
            in {
                QEvent.Type.PaletteChange,
                QEvent.Type.ApplicationPaletteChange,
            }
        ):
            refresh_semantic_status_style(watched)

        if (
            isinstance(watched, QWidget)
            and event.type() == QEvent.Type.ToolTip
            and isinstance(event, QHelpEvent)
            and watched.property("_semanticStatusRole")
            and watched.toolTip()
        ):
            role = str(watched.property("_semanticStatusRole"))
            background = QColor("#33434a")
            foreground = (
                QColor("#f8faf9")
                if role == "neutral"
                else color_with_text_contrast(
                    base_status_color(role),
                    background,
                )
            )
            text = escape(watched.toolTip()).replace("\r\n", "\n")
            text = text.replace("\r", "\n").replace("\n", "<br>")
            QToolTip.showText(
                event.globalPos(),
                f'<span style="color: {foreground.name()}">{text}</span>',
                watched,
                watched.rect(),
            )
            return True

        if (
            event.type() == QEvent.Type.Enter
            and isinstance(watched, QWidget)
        ):
            self._update_cell_widget_hover(watched)

        if (
            isinstance(watched, QAbstractScrollArea)
            and event.type() == QEvent.Type.Show
        ):
            install_shape_aware_scrollbars(watched)

        if (
            isinstance(watched, QAbstractItemView)
            and event.type() == QEvent.Type.Show
        ):
            # Keep wheel movement tied to the shared pixel step across views.
            watched.setVerticalScrollMode(
                QAbstractItemView.ScrollMode.ScrollPerPixel
            )
            watched.setHorizontalScrollMode(
                QAbstractItemView.ScrollMode.ScrollPerPixel
            )
            configure_standard_wheel_scrollbar(watched.verticalScrollBar())
            configure_standard_wheel_scrollbar(watched.horizontalScrollBar())

        if (
            isinstance(watched, (QTableView, QTreeView))
            and event.type() == QEvent.Type.Show
        ):
            watched.setSelectionBehavior(
                QAbstractItemView.SelectionBehavior.SelectRows
            )
            if isinstance(watched, QTableView):
                watched.setAlternatingRowColors(True)
                watched.setShowGrid(True)
                watched.verticalHeader().setDefaultSectionSize(
                    TABLE_ROW_HEIGHT
                )
            watched.setMouseTracking(True)
            viewport = watched.viewport()
            viewport.setMouseTracking(True)
            if not viewport.property(_TABLE_VIEWPORT_POLICY_PROPERTY):
                viewport.setToolTip(" ")
                viewport.installEventFilter(self)
                viewport.setProperty(_TABLE_VIEWPORT_POLICY_PROPERTY, True)
            header = (
                watched.horizontalHeader()
                if isinstance(watched, QTableView)
                else watched.header()
            )
            header.setStretchLastSection(False)
            fill_header = (
                watched.property(_TABLE_HEADER_FILL_ENABLED_PROPERTY)
                is not False
            )
            header.setSectionResizeMode(
                QHeaderView.ResizeMode.Interactive
                if fill_header
                else QHeaderView.ResizeMode.Fixed
            )
            if not watched.property(_TABLE_VIEW_POLICY_PROPERTY):
                delegate = watched.itemDelegate()
                if type(delegate) is QStyledItemDelegate:
                    watched.setItemDelegate(ApplicationTableRowDelegate(watched))
                watched.setProperty(_TABLE_VIEW_POLICY_PROPERTY, True)
                if fill_header:
                    self._fill_header(watched)
            return False

        if (
            event.type() == QEvent.Type.Resize
            and isinstance(watched, QWidget)
            and watched.property(_TABLE_VIEWPORT_POLICY_PROPERTY)
        ):
            parent = watched.parentWidget()
            if (
                isinstance(parent, (QTableView, QTreeView))
                and parent.viewport() is watched
            ):
                self._schedule_header_fill(parent, watched)

        view = None
        viewport = None
        if isinstance(event, QHelpEvent) and isinstance(watched, QWidget):
            candidate = watched
            while candidate is not None:
                if isinstance(candidate, (QTableView, QTreeView)):
                    candidate_viewport = candidate.viewport()
                    if (
                        watched is candidate
                        or watched is candidate_viewport
                        or candidate_viewport.isAncestorOf(watched)
                    ):
                        view = candidate
                        viewport = candidate_viewport
                    break
                candidate = candidate.parentWidget()
        if view is not None and event.type() == QEvent.Type.ToolTip and isinstance(
            event, QHelpEvent
        ):
            position = viewport.mapFromGlobal(event.globalPos())
            index = view.indexAt(position)
            delegate = view.itemDelegate()
            tooltip_at_position = getattr(
                delegate,
                "tooltip_at_position",
                None,
            )
            value = (
                tooltip_at_position(index, position)
                if index.isValid() and callable(tooltip_at_position)
                else None
            )
            if not value and index.isValid():
                value = index.data(Qt.ItemDataRole.DisplayRole)
            text = "" if value is None else str(value)
            if not text:
                QToolTip.hideText()
            else:
                tooltip = escape(text).replace("\r\n", "\n").replace("\r", "\n")
                tooltip = tooltip.replace("\n", "<br>")
                QToolTip.showText(
                    event.globalPos(),
                    tooltip,
                    viewport,
                    view.visualRect(index),
                )
            return True

        return False

    def _update_cell_widget_hover(self, widget: QWidget) -> None:
        candidate = widget
        while candidate is not None:
            if isinstance(candidate, (QTableView, QTreeView)):
                viewport = candidate.viewport()
                if widget is not viewport and viewport.isAncestorOf(widget):
                    delegate = candidate.itemDelegate()
                    if isinstance(delegate, ApplicationTableRowDelegate):
                        position = viewport.mapFromGlobal(QCursor.pos())
                        index = candidate.indexAt(position)
                        delegate.set_hovered_row(
                            index.row() if index.isValid() else -1
                        )
                return
            candidate = candidate.parentWidget()

    def _fill_header(self, view) -> None:
        header = (
            view.horizontalHeader()
            if isinstance(view, QTableView)
            else view.header()
        )
        sections = [
            section
            for section in range(header.count())
            if not header.isSectionHidden(section)
        ]
        if not sections:
            return

        minimum = max(header.minimumSectionSize(), 1)
        maximum = max(header.maximumSectionSize(), minimum)
        fit_widget_columns = view.property(
            _TABLE_FIT_CELL_WIDGET_COLUMNS_PROPERTY
        ) or ()
        try:
            fit_widget_columns = {int(section) for section in fit_widget_columns}
        except TypeError:
            fit_widget_columns = set()
        minimums = {
            section: min(
                max(
                    minimum,
                    header.sectionSizeHint(section),
                    self._cell_widget_column_size_hint(view, section)
                    if section in fit_widget_columns
                    else 0,
                ),
                maximum,
            )
            for section in sections
        }
        viewport_width = view.viewport().width()
        if viewport_width <= 0:
            return
        target = min(
            max(viewport_width, sum(minimums.values())),
            maximum * len(sections),
        )
        weights = {
            section: max(header.sectionSize(section), 1)
            for section in sections
        }
        widths: dict[int, int] = {}
        active = list(sections)
        remaining = target

        while active:
            weight_total = sum(weights[section] for section in active)
            constrained = []
            for section in active:
                proposed = remaining * weights[section] / weight_total
                if proposed < minimums[section]:
                    widths[section] = minimums[section]
                    constrained.append(section)
                elif proposed > maximum:
                    widths[section] = maximum
                    constrained.append(section)
            if constrained:
                remaining -= sum(widths[section] for section in constrained)
                active = [
                    section for section in active if section not in constrained
                ]
                continue

            raw = {
                section: remaining * weights[section] / weight_total
                for section in active
            }
            for section in active:
                widths[section] = int(raw[section])
            remainder = remaining - sum(widths[section] for section in active)
            for section in sorted(
                active,
                key=lambda item: raw[item] - widths[item],
                reverse=True,
            )[:remainder]:
                widths[section] += 1
            break

        for section in sections:
            header.resizeSection(section, widths[section])

    @staticmethod
    def _cell_widget_column_size_hint(view, section: int) -> int:
        model = view.model()
        if model is None:
            return 0
        width = 0
        for row in range(model.rowCount()):
            widget = view.indexWidget(model.index(row, section))
            if widget is not None:
                width = max(
                    width,
                    widget.sizeHint().width(),
                    widget.minimumSizeHint().width(),
                )
        return (
            width + 2 * TABLE_ITEM_HORIZONTAL_PADDING + 2
            if width
            else 0
        )

    def _schedule_header_fill(self, view, viewport) -> None:
        if view.property(_TABLE_HEADER_FILL_ENABLED_PROPERTY) is False:
            return
        if viewport.property(_TABLE_HEADER_FILL_PENDING_PROPERTY):
            return
        viewport.setProperty(_TABLE_HEADER_FILL_PENDING_PROPERTY, True)
        QTimer.singleShot(
            0,
            lambda view=view, viewport=viewport: self._apply_scheduled_header_fill(
                view, viewport
            ),
        )

    def _apply_scheduled_header_fill(self, view, viewport) -> None:
        try:
            viewport.setProperty(_TABLE_HEADER_FILL_PENDING_PROPERTY, False)
            if (
                view.viewport() is viewport
                and view.property(_TABLE_HEADER_FILL_ENABLED_PROPERTY)
                is not False
            ):
                self._fill_header(view)
        except RuntimeError:
            return


# @arch mix-browser.application-visual-style utility | en: Applies shared application-wide control and section hierarchy styles | zh: 应用统一的控件样式与分组层级
def apply_application_style(application: QApplication) -> None:
    """Install shared application styling and widget interaction policies."""
    application.setStyle("Fusion")
    install_application_dialog_chrome(application)
    if not application.property(_APPLICATION_WIDGET_POLICY_PROPERTY):
        policy = _ApplicationWidgetInteractionPolicy(application)
        application.installEventFilter(policy)
        application.setProperty(_APPLICATION_WIDGET_POLICY_PROPERTY, True)

    palette = application.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#f2f5f5"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#263238"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#f8fafa"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#263238"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#263238"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0f766e"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    active_text_colors = {
        QPalette.ColorRole.WindowText: "#263238",
        QPalette.ColorRole.Text: "#263238",
        QPalette.ColorRole.ButtonText: "#34434a",
        QPalette.ColorRole.PlaceholderText: "#65747a",
        QPalette.ColorRole.Link: "#0f766e",
        QPalette.ColorRole.LinkVisited: "#0b625c",
        QPalette.ColorRole.ToolTipText: "#263238",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.Mid: "#b8c7c5",
    }
    for color_group in (
        QPalette.ColorGroup.Active,
        QPalette.ColorGroup.Inactive,
    ):
        for color_role, color in active_text_colors.items():
            palette.setColor(color_group, color_role, QColor(color))
    disabled_text_colors = {
        QPalette.ColorRole.WindowText: "#879397",
        QPalette.ColorRole.Text: "#879397",
        QPalette.ColorRole.ButtonText: "#879397",
        QPalette.ColorRole.PlaceholderText: "#879397",
        QPalette.ColorRole.Link: "#879397",
        QPalette.ColorRole.LinkVisited: "#879397",
        QPalette.ColorRole.ToolTipText: "#879397",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.Mid: "#b8c7c5",
    }
    for color_role, color in disabled_text_colors.items():
        palette.setColor(
            QPalette.ColorGroup.Disabled,
            color_role,
            QColor(color),
        )
    application.setPalette(palette)
    palette = application.palette()
    button_background = "#ffffff"
    button_text = "#34434a"
    button_border = "#c8d3d5"
    popup_button_right_padding = (
        POPUP_TOOL_BUTTON_MENU_AREA_WIDTH
        + POPUP_TOOL_BUTTON_TEXT_ARROW_GAP
    )
    popup_arrow_right = (
        POPUP_TOOL_BUTTON_MENU_AREA_WIDTH - POPUP_TOOL_BUTTON_ARROW_SIZE
    ) // 2
    normal_border = palette.color(QPalette.ColorRole.Mid).name()
    hover_background = "#edf4f3"
    active_border = "#9fc8c1"
    pressed_background = "#dcefeb"
    disabled_background = "#edf1f1"
    disabled_text = "#879397"
    disabled_border = "#d7dfe6"
    description_text = palette.color(QPalette.ColorRole.PlaceholderText).name()
    application.setStyleSheet(
        f"""
        QToolTip {{
            color: #f8faf9;
            background: #33434a;
            border: none;
            border-radius: 4px;
            padding: 2px 5px;
            font-size: 8pt;
        }}
        QWidget {{
            color: #263238;
            font-family: "Segoe UI";
            font-size: 9pt;
        }}
        QWidget:disabled {{
            color: #879397;
        }}
        QMenu::indicator {{
            width: 16px;
            height: 16px;
        }}
        QMenu::indicator:checked {{
            image: url("{_MENU_CHECK_ICON}");
        }}
        QWidget#workspacePanelArea {{
            background: {DEFAULT_WORKSPACE_PANEL_BACKGROUND_COLOR};
        }}
        QWidget#windowRoot {{
            background: {DEFAULT_WORKSPACE_PANEL_BACKGROUND_COLOR};
        }}
        QMainWindow#mixBrowserWindow {{
            background: {DEFAULT_WORKSPACE_PANEL_BACKGROUND_COLOR};
            border: 1px solid #d7dfe6;
        }}
        QStatusBar {{
            color: #263238;
            background: {DEFAULT_WORKSPACE_PANEL_BACKGROUND_COLOR};
            border-top: 1px solid #d7dfe6;
        }}
        QWidget#BrowserTableStatusBar,
        QWidget#BrowserPreviewStatusBar {{
            color: #263238;
            background: {DEFAULT_WORKSPACE_PANEL_BACKGROUND_COLOR};
            border-top: 1px solid #d7dfe6;
        }}
        QFrame#windowTitleBar {{
            background: #ffffff;
            border: none;
            border-bottom: 1px solid #dce4e4;
        }}
        QLabel#windowTitleLabel {{
            color: #34434a;
            background: transparent;
            border: none;
            font-weight: 600;
        }}
        QToolButton#windowMinimizeButton,
        QToolButton#windowMaximizeButton,
        QToolButton#windowCloseButton {{
            color: #34434a;
            background: transparent;
            border: none;
            border-radius: 0px;
            padding: 0px;
        }}
        QToolButton#windowMinimizeButton:hover,
        QToolButton#windowMaximizeButton:hover {{
            background: #edf4f3;
        }}
        QTabWidget {{
            background: transparent;
        }}
        QTabWidget::pane {{
            background: transparent;
            border: none;
            top: 0px;
        }}
        QTabBar {{
            background: transparent;
            border: none;
        }}
        QTabBar::tab {{
            color: #526268;
            background: transparent;
            border: 1px solid transparent;
            border-top-left-radius: 6px;
            border-top-right-radius: 6px;
            border-bottom-left-radius: 0px;
            border-bottom-right-radius: 0px;
            margin: 0px;
            padding: 2px 10px;
            min-height: 18px;
        }}
        QTabBar::tab:hover {{
            background: #edf4f3;
            border-color: #d8e6e4;
        }}
        QTabBar::tab:selected {{
            color: #0f625c;
            background: #e5f1ef;
            border-color: #b7d6d1;
            border-bottom-color: transparent;
        }}
        QTabBar::tab:selected:hover {{
            background: #dcefeb;
            border-color: #9fc8c1;
            border-bottom-color: transparent;
        }}
        QWidget#applicationConnectedTabsPanel {{
            background: #eaeaea;
            border: none;
        }}
        QFrame#applicationConnectedTabsStrip {{
            min-height: 26px;
            max-height: 26px;
            background: #eaeaea;
            border: none;
            border-top-left-radius: 7px;
            border-top-right-radius: 7px;
        }}
        QTabBar#applicationConnectedTabBar {{
            background: transparent;
            border: none;
        }}
        QWidget#applicationConnectedTabsStack {{
            background: transparent;
            border: none;
        }}
        QTabBar::close-button {{
            subcontrol-position: right;
            subcontrol-origin: margin;
            margin-left: 5px;
            padding: 2px;
            border-radius: 3px;
        }}
        QTabBar::close-button:hover {{
            background: #c42b1c;
        }}
        QWidget#browserTabCloseSlot {{
            background: transparent;
        }}
        QToolButton#browserTabCloseButton {{
            background: transparent;
            border: none;
            border-radius: 4px;
            padding: 0px;
        }}
        QToolButton#browserTabCloseButton:hover {{
            background: #c42b1c;
        }}
        QFrame#messageDialogSurface {{
            background: #ffffff;
            border: 1px solid #d7dfe6;
            border-radius: 9px;
        }}
        QDialog[applicationDialogChrome="true"] {{
            background: transparent;
        }}
        QFrame#messageDialogTitleBar {{
            background: transparent;
            border: none;
            border-bottom: 1px solid #e5ebeb;
            border-top-left-radius: 8px;
            border-top-right-radius: 8px;
        }}
        QLabel#messageDialogTitle {{
            color: #45545a;
            font-size: 9pt;
            font-weight: 600;
        }}
        QLabel#messageDialogIcon,
        QLabel#messageDialogText {{
            background: transparent;
            border: none;
        }}
        QLabel#shpExportImpactNotice {{
            color: #164e63;
            background: #eaf5f3;
            border: 1px solid #9fc8c1;
            border-radius: 4px;
            padding: 6px 8px;
            font-weight: 600;
        }}
        QToolButton#messageDialogCloseButton {{
            background: transparent;
            border: none;
            border-radius: 4px;
        }}
        QToolButton#messageDialogCloseButton:hover {{
            background: #c42b1c;
        }}
        QPushButton#messageDialogButton,
        QPushButton[dialogRole="neutral"],
        QPushButton[dialogRole="reject"] {{
            color: #34434a;
            background: #ffffff;
            border: 1px solid #c8d3d5;
            border-radius: 4px;
            padding: 3px 12px;
            qproperty-pressShadowColor: #a7b5b6;
        }}
        QPushButton#messageDialogButton:hover,
        QPushButton[dialogRole="neutral"]:hover,
        QPushButton[dialogRole="reject"]:hover {{
            background: #edf4f3;
            border-color: #9fc8c1;
        }}
        QPushButton#messageDialogButton[dialogRole="accept"],
        QPushButton[dialogRole="accept"] {{
            color: #ffffff;
            background: #0f766e;
            border-color: #0f766e;
            qproperty-pressShadowColor: #075650;
        }}
        QPushButton#messageDialogButton[dialogRole="warning"],
        QPushButton[dialogRole="warning"] {{
            color: #754f00;
            background: #fff2c7;
            border-color: #e1bd5e;
            qproperty-pressShadowColor: #b98d2e;
        }}
        QPushButton#messageDialogButton[dialogRole="warning"]:hover,
        QPushButton[dialogRole="warning"]:hover {{
            background: #ffebad;
            border-color: #d4a83c;
        }}
        QPushButton#messageDialogButton[dialogRole="destructive"],
        QPushButton[dialogRole="destructive"] {{
            color: #a4261a;
            background: #fff8f7;
            border-color: #e3c4c0;
            qproperty-pressShadowColor: #b7635b;
        }}
        QPushButton#messageDialogButton[dialogRole="destructive"]:hover,
        QPushButton[dialogRole="destructive"]:hover {{
            background: #ffefed;
            border-color: #d68a82;
        }}
        QPushButton#messageDialogButton[dialogRole="accept"]:hover,
        QPushButton[dialogRole="accept"]:hover {{
            background: #0b625c;
            border-color: #0b625c;
        }}
        QPushButton#messageDialogButton:disabled,
        QPushButton[dialogRole="neutral"]:disabled,
        QPushButton[dialogRole="reject"]:disabled,
        QPushButton[dialogRole="accept"]:disabled,
        QPushButton[dialogRole="warning"]:disabled,
        QPushButton[dialogRole="destructive"]:disabled {{
            color: #879397;
            background: #edf1f1;
            border-color: #d7dfe6;
        }}
        QMenuBar#applicationMenuBar {{
            color: #34434a;
            background: transparent;
            border: none;
        }}
        QMenuBar#applicationMenuBar::item {{
            background: transparent;
            border-radius: 3px;
            padding: 4px 8px;
        }}
        QMenuBar#applicationMenuBar::item:selected {{
            background: #edf4f3;
        }}
        QComboBox {{
            color: #263238;
            background: #ffffff;
            border: 1px solid #d7dfe6;
            border-radius: 6px;
            padding: 3px {ROUNDED_COMBO_BOX_TEXT_EDGE_GAP}px;
        }}
        QComboBox:hover {{
            border-color: #b8d4cf;
        }}
        QComboBox:focus {{
            border: 2px solid #0f766e;
            padding: 2px {ROUNDED_COMBO_BOX_TEXT_EDGE_GAP - 1}px;
        }}
        QComboBox::drop-down {{
            subcontrol-origin: padding;
            subcontrol-position: right center;
            width: {ROUNDED_COMBO_BOX_DROPDOWN_WIDTH}px;
            border: none;
            border-top-right-radius: 5px;
            border-bottom-right-radius: 5px;
        }}
        QComboBox::down-arrow {{
            image: url("{_COMBO_DOWN_ARROW}");
            width: 12px;
            height: 12px;
        }}
        QComboBox QAbstractItemView {{
            color: #263238;
            background: #ffffff;
            border: 1px solid #d7dfe6;
            selection-color: #173b38;
            selection-background-color: #dcefeb;
            outline: none;
        }}
        QComboBox QAbstractItemView::item {{
            padding: 4px 8px;
        }}
        QComboBox QAbstractItemView::item:hover {{
            background: #edf4f3;
        }}
        QComboBox QAbstractItemView::item:selected {{
            color: #173b38;
            background: #dcefeb;
        }}
        QListWidget::item:hover {{
            color: #173b38;
            background: {hover_background};
        }}
        QMenu#roundedMenu {{
            color: {ROUNDED_MENU_TEXT_COLOR};
            background: transparent;
            border: none;
            padding: 8px;
        }}
        QMenu#roundedMenu::item {{
            padding: 6px 28px 6px {ROUNDED_MENU_ITEM_LEFT_PADDING}px;
            margin: 1px 0px;
            border-radius: 4px;
        }}
        QMenu#roundedMenu[contentSizedDropdown="true"]::item {{
            padding-right: 12px;
        }}
        QMenu#roundedMenu::item:selected {{
            color: {ROUNDED_MENU_SELECTED_TEXT_COLOR};
            background: #dcefeb;
        }}
        QMenu#roundedMenu::item:disabled,
        QMenu#roundedMenu::item:disabled:selected {{
            color: {ROUNDED_MENU_DISABLED_TEXT_COLOR};
            background: transparent;
        }}
        QMenu#roundedMenu::separator {{
            height: 1px;
            background: #dce4e4;
            margin: 4px 8px;
        }}
        QTableView {{
            color: {TABLE_TEXT_COLOR};
            background: {TABLE_BACKGROUND_COLOR};
            alternate-background-color: {TABLE_ALTERNATE_BACKGROUND_COLOR};
            border: 1px solid {TABLE_GRIDLINE_COLOR};
            gridline-color: {TABLE_GRIDLINE_COLOR};
            selection-background-color: {TABLE_SELECTION_BACKGROUND_COLOR};
            selection-color: {TABLE_SELECTION_TEXT_COLOR};
            outline: none;
        }}
        QTableView::item {{
            padding: {TABLE_ITEM_VERTICAL_PADDING}px
                {TABLE_ITEM_HORIZONTAL_PADDING}px;
        }}
        QTableView::item:selected {{
            color: {TABLE_SELECTION_TEXT_COLOR};
            background: {TABLE_SELECTION_BACKGROUND_COLOR};
        }}
        QTableView QHeaderView::section {{
            color: {TABLE_HEADER_TEXT_COLOR};
            background: {TABLE_HEADER_BACKGROUND_COLOR};
            border: 0px;
            border-right: 1px solid {TABLE_HEADER_RIGHT_BORDER_COLOR};
            border-bottom: 1px solid {TABLE_HEADER_BOTTOM_BORDER_COLOR};
            padding: {TABLE_HEADER_VERTICAL_PADDING}px
                {TABLE_HEADER_HORIZONTAL_PADDING}px;
            font-weight: 700;
        }}
        QTableView QHeaderView::section:last {{
            border-right: none;
        }}
        QTableView QTableCornerButton::section {{
            background: {TABLE_HEADER_BACKGROUND_COLOR};
            border: none;
            border-right: 1px solid {TABLE_HEADER_RIGHT_BORDER_COLOR};
            border-bottom: 1px solid {TABLE_HEADER_BOTTOM_BORDER_COLOR};
        }}
        QScrollArea {{
            background: transparent;
        }}
        QScrollArea > QWidget#qt_scrollarea_viewport {{
            background: transparent;
        }}
        QPushButton, QToolButton {{
            color: {button_text};
            background-color: {button_background};
            border: 1px solid {button_border};
            border-radius: 4px;
            padding: 3px 10px;
        }}
        QPushButton {{
            qproperty-pressShadowColor: #a7b5b6;
        }}
        QToolButton {{
            padding: 3px 6px;
        }}
        QToolButton[popupControl="true"] {{
            color: #263238;
            background: #ffffff;
            border: 1px solid #d7dfe6;
            border-radius: 6px;
            padding: 2px {popup_button_right_padding}px 2px
                {POPUP_TOOL_BUTTON_TEXT_LEFT_PADDING}px;
            text-align: left;
        }}
        QToolButton[popupControl="true"]:hover,
        QToolButton[popupControl="true"]:pressed {{
            background: #ffffff;
            border-color: #b8d4cf;
        }}
        QToolButton[popupControl="true"]:focus {{
            border: 2px solid #0f766e;
            padding: 1px {popup_button_right_padding - 1}px 1px
                {POPUP_TOOL_BUTTON_TEXT_LEFT_PADDING - 1}px;
        }}
        QToolButton[popupControl="true"]::menu-button {{
            subcontrol-origin: padding;
            subcontrol-position: right center;
            width: {POPUP_TOOL_BUTTON_MENU_AREA_WIDTH}px;
            border: none;
            border-top-right-radius: 5px;
            border-bottom-right-radius: 5px;
        }}
        QToolButton[popupControl="true"]::menu-indicator {{
            subcontrol-origin: padding;
            subcontrol-position: right center;
            right: {popup_arrow_right}px;
            width: {POPUP_TOOL_BUTTON_ARROW_SIZE}px;
            height: {POPUP_TOOL_BUTTON_ARROW_SIZE}px;
        }}
        QToolButton#ClearSortButton,
        QToolButton#InteractionHelpButton,
        QToolButton#PaletteSelectionHelpButton,
        QToolButton[flatButton="true"] {{
            background-color: transparent;
            border: none;
            padding: 0px;
        }}
        QToolButton#ClearSortButton:hover,
        QToolButton#InteractionHelpButton:hover,
        QToolButton#PaletteSelectionHelpButton:hover,
        QToolButton[flatButton="true"]:hover {{
            background-color: {hover_background};
        }}
        QPushButton:hover, QToolButton:hover,
        QPushButton:focus, QToolButton:focus {{
            background-color: {hover_background};
            border-color: {active_border};
        }}
        QPushButton:pressed, QToolButton:pressed {{
            background-color: {pressed_background};
            border-color: {active_border};
        }}
        QPushButton:default {{
            border-color: {active_border};
        }}
        QPushButton:disabled, QToolButton:disabled {{
            color: {disabled_text};
            background-color: {disabled_background};
            border-color: {disabled_border};
        }}
        QToolButton#BreadcrumbButton {{
            color: #526268;
            background: transparent;
            border: 1px solid transparent;
            border-radius: 3px;
            margin: 0px 2px;
            padding: 2px 9px;
            min-height: 19px;
        }}
        QToolButton#BreadcrumbButton:hover,
        QToolButton#BreadcrumbButton:focus,
        QToolButton#BreadcrumbButton:pressed {{
            background: #edf4f3;
            border-color: #d8e6e4;
        }}
        QToolButton#BreadcrumbButton[breadcrumbCurrent="true"] {{
            color: #0f625c;
            background: #e5f1ef;
            border-color: #c5ddd8;
        }}
        QLabel#BreadcrumbSeparator {{
            color: #718187;
            background: transparent;
            border: none;
        }}
        QCheckBox {{
            spacing: 7px;
        }}
        QCheckBox::indicator {{
            width: 12px;
            height: 12px;
            background: #ffffff;
            border: 1px solid #475569;
            border-radius: 0px;
        }}
        QCheckBox::indicator:hover,
        QCheckBox[checkableRowHovered="true"]::indicator {{
            background: #edf4f3;
            border-color: #0f766e;
        }}
        QCheckBox::indicator:checked {{
            background: #0f766e;
            border-color: #0b5d57;
            image: url("{_CHECKBOX_CHECK_ICON}");
        }}
        QCheckBox::indicator:indeterminate {{
            background: #0f766e;
            border-color: #0b5d57;
            image: url("{_CHECKBOX_INDETERMINATE_ICON}");
        }}
        QCheckBox::indicator:disabled {{
            background: #edf1f1;
            border-color: #d7dfe6;
        }}
        QCheckBox::indicator:checked:disabled {{
            background: #b8c7c5;
            border-color: #a7b5b6;
        }}
        QCheckBox::indicator:indeterminate:disabled {{
            background: #b8c7c5;
            border-color: #a7b5b6;
        }}
        QCheckBox#messageDialogMultiSelectOption {{
            color: #526268;
            spacing: 7px;
            padding: 2px 4px;
        }}
        QCheckBox#messageDialogMultiSelectOption:hover {{
            color: #0f625c;
        }}
        QCheckBox#messageDialogMultiSelectOption::indicator {{
            width: 16px;
            height: 16px;
            background: #ffffff;
            border: 1px solid #475569;
            border-radius: 3px;
        }}
        QCheckBox#messageDialogMultiSelectOption::indicator:hover {{
            background: #edf4f3;
            border-color: #0f766e;
        }}
        QCheckBox#messageDialogMultiSelectOption::indicator:checked {{
            background: #0f766e;
            border-color: #0b5d57;
            image: url("{_CHECKBOX_CHECK_ICON}");
        }}
        QCheckBox#messageDialogMultiSelectOption::indicator:disabled {{
            background: #edf1f1;
            border-color: #d7dfe6;
        }}
        QCheckBox#messageDialogMultiSelectOption::indicator:checked:disabled {{
            background: #b8c7c5;
            border-color: #a7b5b6;
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 11px;
            margin: 0px;
        }}
        QScrollBar:horizontal {{
            background: transparent;
            height: 11px;
            margin: 0px;
        }}
        QScrollBar::handle:vertical,
        QScrollBar::handle:horizontal {{
            background: #b8c4c6;
            border-radius: 0px;
            margin: 1px;
            min-height: 28px;
            min-width: 28px;
        }}
        QScrollBar::handle:vertical:hover,
        QScrollBar::handle:horizontal:hover {{
            background: #94a6a8;
        }}
        QScrollBar::handle:vertical:pressed,
        QScrollBar::handle:horizontal:pressed {{
            background: #71898c;
        }}
        QScrollBar::add-line:vertical,
        QScrollBar::sub-line:vertical {{
            height: 0px;
            border: none;
            background: transparent;
        }}
        QScrollBar::add-line:horizontal,
        QScrollBar::sub-line:horizontal {{
            width: 0px;
            border: none;
            background: transparent;
        }}
        QScrollBar::add-page:vertical,
        QScrollBar::sub-page:vertical,
        QScrollBar::add-page:horizontal,
        QScrollBar::sub-page:horizontal {{
            background: transparent;
        }}
        QAbstractScrollArea::corner {{
            background: transparent;
        }}
        QGroupBox {{
            font-weight: normal;
            border: 1px solid {normal_border};
            border-radius: 4px;
            margin-top: 0px;
            padding: 12px 10px 10px 10px;
        }}
        QGroupBox#ShpFrameExportPreviewGroup {{
            padding-bottom: 0px;
        }}
        QLabel[visualRole="groupHeading"] {{
            font-weight: 600;
        }}
        QLabel[visualRole="description"] {{
            color: {description_text};
        }}
        QWidget[shpExportOutputEmphasis="true"]:enabled {{
            color: #1d4ed8;
        }}
        QComboBox[shpExportOutputEmphasis="true"] {{
            color: #1d4ed8;
        }}
        QComboBox[shpExportOutputEmphasis="true"]
            QAbstractItemView::item:selected {{
            color: #1d4ed8;
        }}
        QComboBox[shpExportOutputEmphasis="true"]
            QAbstractItemView::item:disabled,
        QComboBox[shpExportOutputEmphasis="true"]
            QAbstractItemView::item:disabled:selected {{
            color: {disabled_text};
        }}
        QMenu#roundedMenu[shpExportOutputEmphasis="true"]::item,
        QMenu#roundedMenu[shpExportOutputEmphasis="true"]::item:selected {{
            color: #1d4ed8;
        }}
        QMenu#roundedMenu[shpExportOutputEmphasis="true"]::item:disabled,
        QMenu#roundedMenu[shpExportOutputEmphasis="true"]::item:disabled:selected {{
            color: {ROUNDED_MENU_DISABLED_TEXT_COLOR};
        }}
        """
    )
    install_rounded_context_menus(application)


# @arch mix-browser.mark-menu-tool-button utility | en: Marks a tool button for the shared compact popup-arrow style | zh: 标记工具按钮以应用全局紧凑弹出箭头样式
def mark_menu_tool_button(button: QToolButton) -> None:
    button.setProperty("popupControl", True)
    style = button.style()
    style.unpolish(button)
    style.polish(button)
    button.updateGeometry()
