from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from PySide6.QtCore import (
    QAbstractTableModel,
    QCoreApplication,
    QEvent,
    QModelIndex,
    QRect,
    QRegularExpression,
    QSize,
    Qt,
)
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QTableView,
    QStyle,
    QStyleOptionButton,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from mix_browser.features.browser.asset_preview import (
    load_cached_game_palette_catalog,
)
from mix_browser.features.archive.loader import MixArchiveLoader
from mix_browser.features.browser.recursive_search import (
    SearchOutcome,
    SearchRoot,
    search_from_root,
)
from mix_browser.features.browser.shp_sequences import (
    _ART_ANIMATION_REFERENCE_ROLES,
)
from mix_browser.shared.button_style import (
    ApplicationDialogButtonBox as QDialogButtonBox,
)
from mix_browser.shared.inline_message_frame import InlineMessageFrame
from mix_browser.shared.scrollbar import install_shape_aware_scrollbars
from mix_browser.shared.window_chrome import ApplicationDialog


@dataclass(frozen=True)
class ArtArtReference:
    variant: str
    key: str
    source_section: str
    target_section: str
    source: str
    target_asset: str = ""


@dataclass(frozen=True)
class ArtArtReferenceScanResult:
    references: tuple[ArtArtReference, ...]
    available_assets: frozenset[str]
    search_roots: tuple[SearchRoot, ...]


def _decode_art_sections(text: str) -> dict[str, tuple[tuple[str, str], ...]]:
    sections: dict[str, list[tuple[str, str]]] = {}
    current = ""
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith((";", "#", "//")):
            continue
        if stripped.startswith("[") and "]" in stripped:
            current = stripped[1 : stripped.index("]")].strip()
            sections.setdefault(current, [])
            continue
        if not current or "=" not in raw_line:
            continue
        key, value = raw_line.split("=", 1)
        key = key.strip()
        value = value.split(";", 1)[0].strip()
        if key:
            sections[current].append((key, value))
    return {name: tuple(values) for name, values in sections.items()}


def _reference_targets(
    sections: dict[str, tuple[tuple[str, str], ...]],
    *,
    variant: str,
    source: str,
    cancellation_requested: Callable[[], bool] | None = None,
) -> tuple[ArtArtReference, ...]:
    folded_sections: dict[str, tuple[str, ...]] = {}
    for section in sections:
        folded_sections.setdefault(section.casefold(), ())
        folded_sections[section.casefold()] += (section,)
    references: list[ArtArtReference] = []
    for source_section, fields in sections.items():
        if cancellation_requested is not None and cancellation_requested():
            raise InterruptedError("Art-to-Art reference scan cancelled.")
        for key, raw_value in fields:
            if key.casefold() not in _ART_ANIMATION_REFERENCE_ROLES:
                continue
            for value in raw_value.split(","):
                if cancellation_requested is not None and cancellation_requested():
                    raise InterruptedError("Art-to-Art reference scan cancelled.")
                target = value.strip().strip("\"'")
                if not target:
                    continue
                if target in sections:
                    target_section = target
                else:
                    candidates = folded_sections.get(target.casefold(), ())
                    if len(candidates) != 1:
                        continue
                    target_section = candidates[0]
                image_value = next(
                    (
                        field_value
                        for field_name, field_value in sections[target_section]
                        if field_name.casefold() == "image"
                    ),
                    "",
                )
                target_asset = image_value.split(",", 1)[0].strip().strip("\"'")
                if not target_asset:
                    target_asset = target_section
                target_asset = target_asset.replace("\\", "/").rsplit("/", 1)[-1]
                if "." not in target_asset:
                    target_asset += ".shp"
                references.append(
                    ArtArtReference(
                        variant,
                        key,
                        source_section,
                        target_section,
                        source,
                        target_asset,
                    )
                )
    return tuple(references)


# @arch mix-browser.scan-cached-art-art-references service | en: Scans cached Art text for forward Art-to-Art references | zh: 扫描缓存 Art 文本中的正向 Art 到 Art 引用
def scan_cached_art_art_references(
    directory: Path,
    *,
    cancellation_requested: Callable[[], bool] | None = None,
) -> tuple[ArtArtReference, ...]:
    catalog = load_cached_game_palette_catalog(directory)
    if catalog is None:
        return ()
    references: list[ArtArtReference] = []
    for variant in catalog.available_variants:
        if cancellation_requested is not None and cancellation_requested():
            raise InterruptedError("Art-to-Art reference scan cancelled.")
        config = catalog.config_for(variant)
        if not config.art_text:
            continue
        references.extend(
            _reference_targets(
                _decode_art_sections(config.art_text),
                variant=variant.upper(),
                source=config.art_source,
                cancellation_requested=cancellation_requested,
            )
        )
    return tuple(references)


# @arch mix-browser.scan-art-art-references-and-assets service | en: Scans cached Art references and checks target assets across the same roots used for navigation | zh: 扫描缓存 Art 引用，并在跳转使用的搜索根中核验目标素材
def scan_cached_art_art_references_and_assets(
    directory: Path,
    search_roots: tuple[SearchRoot, ...],
    archive_loader: MixArchiveLoader,
    *,
    cancellation_requested: Callable[[], bool] | None = None,
) -> ArtArtReferenceScanResult:
    references = scan_cached_art_art_references(
        directory,
        cancellation_requested=cancellation_requested,
    )
    available_assets = find_art_assets_in_roots(
        (reference.target_asset for reference in references),
        search_roots,
        archive_loader,
        cancellation_requested=cancellation_requested,
    )
    return ArtArtReferenceScanResult(
        references,
        available_assets,
        search_roots,
    )


# @arch mix-browser.find-art-assets utility | en: Finds referenced assets across a fixed set of recursive search roots | zh: 在固定的一组递归搜索根中查找被引用的素材
def find_art_assets_in_roots(
    asset_names: Iterable[str],
    search_roots: tuple[SearchRoot, ...],
    archive_loader: MixArchiveLoader,
    *,
    cancellation_requested: Callable[[], bool] | None = None,
) -> frozenset[str]:
    targets = frozenset(
        Path(name.replace("\\", "/")).name.casefold()
        for name in asset_names
        if name.strip()
    )
    if not targets or not search_roots:
        return frozenset()
    if cancellation_requested is not None and cancellation_requested():
        raise InterruptedError("Art asset search cancelled.")

    found: set[str] = set()
    for root in search_roots:
        if cancellation_requested is not None and cancellation_requested():
            raise InterruptedError("Art asset search cancelled.")
        remaining = targets - found
        alternatives = "|".join(
            QRegularExpression.escape(name)
            for name in sorted(remaining)
        )
        expression = rf"(?:^|/)(?:{alternatives})$"
        outcome = search_from_root(
            root,
            expression,
            regular_expression=True,
            archive_loader=archive_loader,
            cancellation_requested=cancellation_requested or (lambda: False),
        )
        if outcome.cancelled:
            raise InterruptedError("Art asset search cancelled.")
        for hit in outcome.hits:
            if hit.type_label.casefold() == "folder":
                continue
            name = hit.relative_path.rsplit("/", 1)[-1].casefold()
            if name in targets:
                found.add(name)
        if found == targets:
            break
    return frozenset(found)


# @arch mix-browser.search-art-asset service | en: Searches ordered roots for one Art target using exact filename matching | zh: 按精确文件名在有序搜索根中查找单个 Art 目标
def search_art_asset_in_roots(
    asset_name: str,
    search_roots: tuple[SearchRoot, ...],
    archive_loader: MixArchiveLoader,
    *,
    cancellation_requested: Callable[[], bool],
) -> SearchOutcome:
    query = Path(asset_name.replace("\\", "/")).name
    for root in search_roots:
        if cancellation_requested():
            return SearchOutcome((), cancelled=True)
        outcome = search_from_root(
            root,
            query,
            regular_expression=False,
            archive_loader=archive_loader,
            cancellation_requested=cancellation_requested,
            result_limit=1,
            stop_on_exact_name_match=True,
        )
        if outcome.cancelled or outcome.hits:
            return outcome
    return SearchOutcome(())


# @arch mix-browser.developer-options-dialog component | en: Presents developer-only runtime diagnostics and feature switches | zh: 展示开发者专用运行时诊断与功能开关
class DeveloperOptionsDialog(ApplicationDialog):
    def __init__(
        self,
        *,
        fallback_palette_search_enabled: bool,
        version_update_controls_enabled: bool,
        container_association_diagnostics_enabled: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Developer Options"))
        self.setMinimumSize(560, 320)
        self.resize(640, 380)

        layout = QVBoxLayout(self)
        heading = QLabel(
            self.tr(
                "Start the Windows executable with --developer-mode, or use run-developer.bat from a source checkout, to show developer tools."
            ),
            self,
        )
        heading.setWordWrap(True)
        layout.addWidget(heading)

        self.fallback_palette_search = QCheckBox(
            self.tr("Enable fallback grayscale palette search"),
            self,
        )
        self.fallback_palette_search.setChecked(fallback_palette_search_enabled)
        self.fallback_palette_search.setToolTip(
            self.tr("Adds the fallback palette filter to Search from Root.")
        )
        layout.addWidget(self.fallback_palette_search)

        self.version_update_controls = QCheckBox(
            self.tr("Show version-update dismissal controls"),
            self,
        )
        self.version_update_controls.setChecked(version_update_controls_enabled)
        self.version_update_controls.setToolTip(
            self.tr("Shows the developer-only dismissal checkbox in version updates.")
        )
        layout.addWidget(self.version_update_controls)

        self.container_association_diagnostics = QCheckBox(
            self.tr("Enable container-association diagnostics"),
            self,
        )
        self.container_association_diagnostics.setChecked(
            container_association_diagnostics_enabled
        )
        self.container_association_diagnostics.setToolTip(
            self.tr("Keeps the developer-only default-handler recovery path available.")
        )
        layout.addWidget(self.container_association_diagnostics)
        layout.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


_REFERENCE_ASSET_ROLE = Qt.ItemDataRole.UserRole + 1
_REFERENCE_ASSET_AVAILABLE_ROLE = Qt.ItemDataRole.UserRole + 2
_REFERENCE_CLICK_ID_ROLE = Qt.ItemDataRole.UserRole + 3


# @arch mix-browser.art-art-reference-table-model component | en: Supplies only the visible Art reference rows for the selected key | zh: 只为当前选中的 key 提供可见 Art 引用行
class _ArtArtReferenceTableModel(QAbstractTableModel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rows: tuple[tuple[ArtArtReference | None, ArtArtReference | None], ...] = ()
        self._available_assets: frozenset[str] | None = None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else 2

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self._rows):
            return None
        reference = self._rows[index.row()][index.column()]
        if reference is None:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return reference.target_section
        if role == _REFERENCE_ASSET_ROLE:
            return reference.target_asset
        if role == _REFERENCE_CLICK_ID_ROLE:
            return (
                reference.variant.casefold(),
                reference.key.casefold(),
                reference.target_section.casefold(),
                reference.target_asset.casefold(),
            )
        if role == _REFERENCE_ASSET_AVAILABLE_ROLE:
            return (
                self._available_assets is None
                or reference.target_asset.casefold() in self._available_assets
            )
        if role == Qt.ItemDataRole.ToolTipRole:
            if (
                self._available_assets is not None
                and reference.target_asset.casefold() not in self._available_assets
            ):
                return QCoreApplication.translate(
                    "MixBrowserWindow",
                    "The referenced Art asset was not found: {0}",
                ).format(reference.target_asset)
            return reference.source_section
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ):
        if role != Qt.ItemDataRole.DisplayRole:
            return None
        if orientation == Qt.Orientation.Horizontal:
            return ("RA2", "YR")[section] if section < 2 else None
        return str(section + 1)

    def set_variants(
        self,
        variants: dict[str, dict[str, list[ArtArtReference]]],
        available_assets: frozenset[str] | None = None,
    ) -> None:
        rows: list[tuple[ArtArtReference | None, ArtArtReference | None]] = []
        ordered: dict[str, list[ArtArtReference]] = {}
        for variant in ("RA2", "YR"):
            ordered[variant] = [
                references[0]
                for _target, references in sorted(
                    variants.get(variant, {}).items(),
                    key=lambda item: item[0].casefold(),
                )
                if references
            ]
        for row in range(max(len(ordered["RA2"]), len(ordered["YR"]))):
            rows.append(
                (
                    ordered["RA2"][row] if row < len(ordered["RA2"]) else None,
                    ordered["YR"][row] if row < len(ordered["YR"]) else None,
                )
            )
        self.beginResetModel()
        self._rows = tuple(rows)
        self._available_assets = available_assets
        self.endResetModel()


# @arch mix-browser.art-art-reference-table-delegate component | en: Paints compact jump actions inside the virtual reference table | zh: 在虚拟化引用表中绘制紧凑跳转操作
class _ArtArtReferenceTableDelegate(QStyledItemDelegate):
    _BUTTON_WIDTH = 62
    _BADGE_PADDING = 12
    _BADGE_GAP = 6

    def __init__(
        self,
        parent: QWidget,
        jump_requested: Callable[[str], None],
    ) -> None:
        super().__init__(parent)
        self._jump_requested = jump_requested
        self._clicked_references: set[tuple[str, ...]] = set()
        self._recent_click: tuple[str, ...] | None = None

    def paint(self, painter: QPainter, option, index: QModelIndex) -> None:
        if not index.data(_REFERENCE_ASSET_ROLE):
            super().paint(painter, option, index)
            return
        button_rect = option.rect.adjusted(
            option.rect.width() - self._BUTTON_WIDTH - 4,
            3,
            -4,
            -3,
        )
        click_id = index.data(_REFERENCE_CLICK_ID_ROLE)
        status_label = ""
        if isinstance(click_id, tuple) and click_id in self._clicked_references:
            status_label = (
                self.tr("Recently clicked")
                if click_id == self._recent_click
                else self.tr("Clicked")
            )
        badge_rect: QRect | None = None
        if status_label:
            badge_width = (
                QFontMetrics(option.font).horizontalAdvance(status_label)
                + self._BADGE_PADDING
            )
            badge_rect = QRect(
                button_rect.left() - badge_width - self._BADGE_GAP,
                option.rect.top() + 3,
                badge_width,
                option.rect.height() - 6,
            )
        text_option = QStyleOptionViewItem(option)
        text_option.rect.setRight(
            (badge_rect.left() if badge_rect is not None else button_rect.left())
            - self._BADGE_GAP
        )
        if not index.data(_REFERENCE_ASSET_AVAILABLE_ROLE):
            text_option.state &= ~QStyle.StateFlag.State_Enabled
            text_option.palette.setColor(
                QPalette.ColorRole.Text,
                option.palette.color(
                    QPalette.ColorGroup.Disabled,
                    QPalette.ColorRole.Text,
                ),
            )
        super().paint(painter, text_option, index)
        button_option = QStyleOptionButton()
        button_option.rect = button_rect
        button_option.palette = option.palette
        button_option.state = (
            QStyle.StateFlag.State_Enabled
            if index.data(_REFERENCE_ASSET_AVAILABLE_ROLE)
            else QStyle.StateFlag.State_None
        )
        button_option.text = self.tr("Jump")
        style = option.widget.style() if option.widget is not None else None
        if style is not None:
            style.drawControl(
                QStyle.ControlElement.CE_PushButton,
                button_option,
                painter,
                option.widget,
            )
        if badge_rect is not None:
            is_recent = click_id == self._recent_click
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(
                QColor("#dbeafe" if is_recent else "#e8eaed")
            )
            painter.drawRoundedRect(badge_rect, 7, 7)
            painter.setPen(QColor("#2563eb" if is_recent else "#626a73"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, status_label)
            painter.restore()

    def sizeHint(self, option, index: QModelIndex) -> QSize:
        size = super().sizeHint(option, index)
        size.setHeight(27 if index.data(_REFERENCE_ASSET_ROLE) else max(27, size.height()))
        return size

    def editorEvent(self, event, model, option, index: QModelIndex) -> bool:
        if (
            index.data(_REFERENCE_ASSET_ROLE)
            and event.type() == QEvent.Type.MouseButtonRelease
            and event.button() == Qt.MouseButton.LeftButton
        ):
            button_rect = option.rect.adjusted(
                option.rect.width() - self._BUTTON_WIDTH - 4,
                3,
                -4,
                -3,
            )
            if button_rect.contains(event.position().toPoint()):
                if not index.data(_REFERENCE_ASSET_AVAILABLE_ROLE):
                    return True
                click_id = index.data(_REFERENCE_CLICK_ID_ROLE)
                if isinstance(click_id, tuple):
                    self._clicked_references.add(click_id)
                    self._recent_click = click_id
                    view = self.parent()
                    if isinstance(view, QTableView):
                        view.viewport().update()
                self._jump_requested(str(index.data(_REFERENCE_ASSET_ROLE)))
                return True
        return super().editorEvent(event, model, option, index)


# @arch mix-browser.art-art-reference-dialog component | en: Presents cached Art-to-Art references in a key list with side-by-side version results | zh: 以 key 列表和并排版本结果展示缓存中的 Art 到 Art 引用
class ArtArtReferenceDialog(ApplicationDialog):
    def __init__(
        self,
        references: Iterable[ArtArtReference],
        *,
        jump_requested: Callable[[str], None],
        available_assets: frozenset[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("art-to-art Segment Check"))
        self.setMinimumSize(740, 420)
        self.resize(900, 620)
        self._jump_requested = jump_requested
        self._available_assets = available_assets
        self._references = tuple(references)
        self._targets_by_key: dict[
            str,
            dict[str, dict[str, list[ArtArtReference]]],
        ] = {}

        layout = QVBoxLayout(self)
        intro = QLabel(
            self.tr(
                "Cached Art configuration references grouped by key type. "
                "Select a key in the left list to compare its RA2 and YR Art sections."
            ),
            self,
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self._search_field = QLineEdit(self)
        self._search_field.setObjectName("artArtReferenceSearch")
        self._search_field.setClearButtonEnabled(True)
        self._search_field.setPlaceholderText(
            self.tr("Search keys, sections, or assets...")
        )
        layout.addWidget(self._search_field)

        self._search_no_matches = InlineMessageFrame(self)
        self._search_no_matches.set_message(
            self.tr("No matching Art references.")
        )
        self._search_no_matches.hide()
        layout.addWidget(self._search_no_matches)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self._key_list = QListWidget(splitter)
        self._key_list.setObjectName("developerKeyList")
        self._key_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self._key_list.setUniformItemSizes(True)
        self._key_list.setSpacing(0)
        self._key_list.setMinimumWidth(210)
        self._key_list.setStyleSheet(
            "QListWidget#developerKeyList::item { padding: 4px 6px; }"
            "QListWidget#developerKeyList::item:selected {"
            " background: #dcefeb; color: #173b38; border-radius: 0px; }"
            "QListWidget#developerKeyList::item:hover {"
            " background: #edf4f3; }"
        )
        self._key_list.currentItemChanged.connect(self._on_key_changed)
        self._search_field.textChanged.connect(self._apply_search_filter)
        install_shape_aware_scrollbars(self._key_list)

        self._targets = QTableView(splitter)
        self._targets_model = _ArtArtReferenceTableModel(self._targets)
        self._targets.setModel(self._targets_model)
        self._targets.setItemDelegate(
            _ArtArtReferenceTableDelegate(self._targets, self._jump_requested)
        )
        self._targets.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._targets.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._targets.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._targets.setShowGrid(False)
        self._targets.verticalHeader().setVisible(False)
        self._targets.verticalHeader().setDefaultSectionSize(27)
        self._targets.horizontalHeader().setStretchLastSection(False)
        self._targets.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self._targets.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self._targets.setMinimumWidth(360)
        install_shape_aware_scrollbars(self._targets)
        splitter.addWidget(self._key_list)
        splitter.addWidget(self._targets)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        layout.addWidget(splitter, 1)

        grouped: dict[str, dict[str, dict[str, list[ArtArtReference]]]] = {}
        for reference in self._references:
            grouped.setdefault(reference.variant, {}).setdefault(
                reference.key,
                {},
            ).setdefault(reference.target_section, []).append(reference)
        for variant, keys in grouped.items():
            for key, targets in keys.items():
                self._targets_by_key.setdefault(key, {})[variant] = targets
        for key in sorted(self._targets_by_key, key=str.casefold):
            item = QListWidgetItem(key, self._key_list)
            item.setData(Qt.ItemDataRole.UserRole, key)

        if not self._references:
            message = InlineMessageFrame(self)
            message.set_message(
                self.tr(
                    "No Art-to-Art references were found in the available cached configuration text."
                )
            )
            layout.insertWidget(1, message)
            splitter.hide()
        elif self._key_list.count():
            self._key_list.setCurrentRow(0)

        self._search_field.setVisible(bool(self._references))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_key_changed(
        self,
        current: QListWidgetItem | None,
        _previous: QListWidgetItem | None,
    ) -> None:
        if current is None:
            self._targets_model.set_variants({})
            return
        key = current.data(Qt.ItemDataRole.UserRole)
        if not isinstance(key, str):
            self._targets_model.set_variants({})
            return
        variants = self._targets_by_key.get(key, {})
        self._targets_model.set_variants(
            self._filtered_variants_for_key(key, variants),
            self._available_assets,
        )
        self._targets.scrollToTop()

    @staticmethod
    def _reference_matches_query(
        reference: ArtArtReference,
        query: str,
    ) -> bool:
        return any(
            query in value.casefold()
            for value in (
                reference.key,
                reference.source_section,
                reference.target_section,
                reference.target_asset,
            )
        )

    def _filtered_variants_for_key(
        self,
        key: str,
        variants: dict[str, dict[str, list[ArtArtReference]]],
    ) -> dict[str, dict[str, list[ArtArtReference]]]:
        query = self._search_field.text().strip().casefold()
        if not query or query in key.casefold():
            return variants
        filtered: dict[str, dict[str, list[ArtArtReference]]] = {}
        for variant, targets in variants.items():
            matching_targets = {
                target_section: references
                for target_section, references in targets.items()
                if references
                and self._reference_matches_query(references[0], query)
            }
            if matching_targets:
                filtered[variant] = matching_targets
        return filtered

    def _apply_search_filter(self, text: str) -> None:
        query = text.strip().casefold()
        current_item = self._key_list.currentItem()
        current_key = (
            current_item.data(Qt.ItemDataRole.UserRole)
            if current_item is not None
            else None
        )
        first_visible: QListWidgetItem | None = None
        current_visible: QListWidgetItem | None = None
        for row in range(self._key_list.count()):
            item = self._key_list.item(row)
            key = item.data(Qt.ItemDataRole.UserRole)
            variants = self._targets_by_key.get(key, {})
            matches = not query or query in str(key).casefold() or any(
                self._reference_matches_query(references[0], query)
                for targets in variants.values()
                for references in targets.values()
                if references
            )
            item.setHidden(not matches)
            if matches:
                first_visible = first_visible or item
                if key == current_key:
                    current_visible = item

        selected_item = current_visible or first_visible
        if selected_item is None:
            self._key_list.setCurrentRow(-1)
            self._targets_model.set_variants({})
            self._search_no_matches.setVisible(bool(query))
            return

        self._search_no_matches.hide()
        if selected_item is not self._key_list.currentItem():
            self._key_list.setCurrentItem(selected_item)
        self._on_key_changed(selected_item, None)

