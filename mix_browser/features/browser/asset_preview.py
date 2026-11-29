from __future__ import annotations

import configparser
import hashlib
import io
import json
import math
import os
import re
import struct
import tempfile
import wave
from array import array
from collections.abc import Callable
from concurrent.futures import (
    CancelledError,
    Future,
    TimeoutError as FutureTimeoutError,
)
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from pathlib import Path
from threading import Event, RLock

from PySide6.QtCore import QCoreApplication, QT_TRANSLATE_NOOP
from PySide6.QtGui import QColor, QImage

from mix_browser.features.archive.dat_format import DatRecord, parse_xcc_dat_contents
from mix_browser.features.archive.domain import (
    MixArchiveIndex,
    MixEntry,
    read_mix_entry_bytes,
    read_mix_entry_prefix,
)
from mix_browser.features.archive.loader import MixArchiveLoader
from mix_browser.features.archive.type_detection import detect_content_type
from mix_browser.shared.application_settings import user_data_directory
from mix_browser.features.browser.document_data import (
    DocumentPreviewResult,
    load_document_preview,
)
from mix_browser.features.browser.file_type_support import (
    DIRECT_PREVIEW_SUFFIXES as _DIRECT_PREVIEW_SUFFIXES,
    DIRECT_PREVIEW_TYPES as _DIRECT_PREVIEW_TYPES,
    MAX_DAT_PREVIEW_BYTES as _MAX_DAT_PREVIEW_BYTES,
    MAX_IMAGE_PREVIEW_BYTES as _MAX_IMAGE_BYTES,
    MAX_IMAGE_PREVIEW_PIXELS as _MAX_IMAGE_PIXELS,
    MAX_MEDIA_PREVIEW_BYTES as _MAX_MEDIA_BYTES,
    is_previewable_file,
)


_MAX_SHP_FRAMES = 2048
_MAX_VXL_LIMBS = 32
_MAX_VXL_VOXELS = 300_000
_MAX_VXL_SURFACE_FACES = 120_000
_MAX_HVA_FRAMES = 1024
_MAX_HVA_BYTES = 16 * 1024 * 1024
_VXL_FIXED_HEADER_SIZE = 802
_VXL_LIMB_HEADER_SIZE = 28
_VXL_LIMB_FOOTER_SIZE = 92
_MAX_GAME_PALETTE_ARCHIVES = 2048
_MAX_GAME_PALETTES = 256
_MAX_GAME_RULE_CONFIGS = 16
_MAX_GAME_RULE_CONFIG_BYTES = 4 * 1024 * 1024
_GAME_RULE_CONFIG_NAMES = ("rules.ini", "rulesmd.ini", "art.ini", "artmd.ini")
_PALETTE_RESOURCE_REFERENCE_FIELDS = (
    "image",
    "buildup",
    "bibshape",
    "activeanim",
    "activeanimdamaged",
    "activeanimtwo",
    "activeanimtwodamaged",
    "activeanimthree",
    "activeanimthreedamaged",
    "idleanim",
    "specialanim",
    "specialanimdamaged",
    "specialzoverlay",
    "specialzoverlaydamaged",
)
_ANIMATION_REFERENCE_FIELDS = (
    "anim",
    "animlist",
    "explosion",
    "trailer",
    "traileranim",
    "next",
    "debrisanims",
    "deathanims",
)
_MIN_PALETTE_PREFIX_STEM_LENGTH = 6
_MIN_PALETTE_NAME_SIMILARITY = 0.7
_THEATER_SUFFIXES = {
    "tem": ("unittem.pal", "isotem.pal"),
    "sno": ("unitsno.pal", "isosno.pal"),
    "urb": ("uniturb.pal", "isourb.pal"),
    "des": ("unitdes.pal", "isodes.pal"),
    "lun": ("unitlun.pal", "isolun.pal"),
    "ubn": ("unitubn.pal", "isoubn.pal"),
}
_ISO_ARCHIVE_THEATERS = {
    "tem": "tem",
    "temp": "tem",
    "sno": "sno",
    "snow": "sno",
    "urb": "urb",
    "des": "des",
    "lun": "lun",
    "ubn": "ubn",
}
_THEATER_ARCHIVE_THEATERS = {
    "temperat": "tem",
    "snow": "sno",
    "snowmd": "sno",
    "urban": "urb",
    "desert": "des",
    "des": "des",
    "lunar": "lun",
    "lun": "lun",
    "urbann": "ubn",
    "ubn": "ubn",
}
_NEW_THEATER_PLACEHOLDER_LETTERS = frozenset({"g", "t"})
_THEATER_LETTER_TO_CODE = {
    "a": "sno",
    "d": "des",
    "l": "lun",
    "n": "ubn",
    "t": "tem",
    "u": "urb",
}
_PaletteCancellationSignal = Event | Callable[[], bool] | None


def _check_preview_cancellation(
    cancellation_event: _PaletteCancellationSignal,
) -> None:
    if cancellation_event is None:
        return
    is_cancelled = (
        cancellation_event()
        if callable(cancellation_event)
        else cancellation_event.is_set()
    )
    if is_cancelled:
        raise CancelledError()


def _cancellation_callback(
    cancellation_event: _PaletteCancellationSignal,
) -> Callable[[], bool] | None:
    if isinstance(cancellation_event, Event):
        return cancellation_event.is_set
    return cancellation_event


def _read_preview_mix_entry_bytes(
    archive: MixArchiveIndex,
    entry: MixEntry,
    *,
    max_bytes: int,
    cancellation_event: _PaletteCancellationSignal,
) -> bytes | None:
    _check_preview_cancellation(cancellation_event)
    data = read_mix_entry_bytes(
        archive,
        entry,
        max_bytes=max_bytes,
        cancellation_requested=_cancellation_callback(cancellation_event),
    )
    _check_preview_cancellation(cancellation_event)
    return data


def _read_preview_path_bytes(
    path: Path,
    *,
    max_bytes: int,
    cancellation_event: _PaletteCancellationSignal,
) -> bytes | None:
    _check_preview_cancellation(cancellation_event)
    try:
        if not path.is_file():
            return None
        size = path.stat().st_size
        if size <= 0 or size > max_bytes:
            return None
        if cancellation_event is None:
            return path.read_bytes()
        buffer = io.BytesIO()
        with path.open("rb") as source:
            remaining = size
            while remaining:
                _check_preview_cancellation(cancellation_event)
                chunk = source.read(min(256 * 1024, remaining))
                if not chunk:
                    return None
                buffer.write(chunk)
                remaining -= len(chunk)
        _check_preview_cancellation(cancellation_event)
        return buffer.getvalue() if buffer.tell() == size else None
    except OSError:
        return None


# @arch mix-browser.indexed-frame model | en: Stores palette-indexed pixels and empty-frame state for one decoded image frame | zh: 保存单个解码图像帧的色盘索引像素与空帧状态
@dataclass(frozen=True)
class IndexedFrame:
    width: int
    height: int
    pixels: bytes
    opaque: bytes | None = None
    is_empty: bool = False


@dataclass(frozen=True)
class PaletteOption:
    name: str
    colors: tuple[tuple[int, int, int], ...]
    color_count: int
    source: str = ""
    group: str = "other"
    asset_pattern: str = ""
    use_categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class _GameArtRuleIndex:
    references: dict[str, tuple[dict[str, str], ...]]
    variants: dict[tuple[str, str], tuple[tuple[str, dict[str, str]], ...]]
    linked_palettes: dict[str, tuple[str, ...]]


_EMPTY_GAME_ART_RULE_INDEX = _GameArtRuleIndex({}, {}, {})


# @arch mix-browser.palette-selection-stage model | en: Defines a palette selection stage and its visible matching rules | zh: 定义色盘选择阶段及其展示的匹配规则
@dataclass(frozen=True)
class PaletteSelectionStage:
    key: str
    title: str
    details: tuple[str, ...]
    detail_format_arguments: tuple[tuple[int, tuple[object, ...]], ...] = ()


PALETTE_SELECTION_STAGES = (
    PaletteSelectionStage(
        "user_defined",
        QT_TRANSLATE_NOOP("EntryPreviewPane", "User Defined"),
        (
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Check palette-library rows in their configured order."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Run each regular expression with a case-insensitive search against the asset basename, including its extension; an unanchored expression can match part of the name."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "The first matching row is selected. Blank and invalid expressions do not match; palettes with blank expressions remain available for manual selection."),
        ),
    ),
    PaletteSelectionStage(
        "game_rules",
        QT_TRANSLATE_NOOP("EntryPreviewPane", "Game Rule"),
        (
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Read {0} from the configured game folder and from MIX archives under it, including nested MIX archives."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Resolve rules by asset section name and Art resource references, including buildup, bib, active animation, idle animation, and special overlay assets. NewTheater variants can link a theater-specific asset back to its base section."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Rules [Animations] and animation-reference fields identify animation SHPs; particle Image references identify particle graphics; [OverlayTypes] and [TerrainTypes] identify terrain SHPs; weapon Projectile links identify projectile Image SHPs; [VoxelAnims] identifies unit-palette VXLs."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Use the first applicable target source in this order: non-default CustomPalette; non-default Palette; enabled AltPalette; enabled NewTheater; enabled AnimPalette; enabled TerrainPalette; Cameo/AltCameo and SidebarImage links; ICON/UICO cameo defaults; then animation, building, terrain, or unit defaults inferred from Art fields and file type. Boolean flags accept yes, true, or 1, case-insensitively. Lower-priority target sources are not tried after a source applies."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "When no explicit Art palette rule applies, smoke names containing SMK, wake and leak names, and the Chrono effect family use the animation palette."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "When a projectile rule linked through Image has FirersPalette=yes, use the firing unit's theater unit palette."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "When Art identifies an object with Cameo or AltCameo but no Foundation, infer its SHP as a unit image; Foundation continues to identify building images."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "CustomPalette values none and default are ignored; otherwise replace ~~~ with the theater code and add .pal when needed. Palette values none and default are ignored. An explicit .pal name is used as written; a base name tries the theater-suffixed name before the unsuffixed name. NewTheater maps second-character A, D, L, N, and U to Snow, Desert, Lunar, New Urban, and Urban; G, T, and unmapped letters use the selected theater. Building-buildup SHPs ending in MK use this filename mapping even when no matching Art section is available. Auto uses tem when no theater can be identified. Theater codes are tem, sno, urb, des, lun, and ubn."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Cameo and AltCameo use UnitArt.CameoPalette, default cameo.pal. SidebarImage uses SidebarPalette, also default cameo.pal. An animation variant that matches an Art object family inherits that family's palette rules; otherwise it defaults to anim.pal. If AnimPalette is present but disabled and TerrainPalette does not match, the current rule logic returns the theater unit palette. Building and unit defaults use the theater unit palette; terrain defaults use the theater ISO palette."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Check only the expected name or names returned by the first applicable target source. For each name, compare palette basenames case-insensitively and check current-MIX/same-folder palettes before game-folder palettes. A local copy wins over a game-folder copy with the same basename, even when their colors differ. If multiple local palettes have that basename, choose by the local candidate order: case-insensitive full name, source, then color values. If that source's returned names are absent from both places, continue to inference instead of trying lower-priority target sources."),
        ),
        detail_format_arguments=((0, (", ".join(_GAME_RULE_CONFIG_NAMES),)),),
    ),
    PaletteSelectionStage(
        "inference",
        QT_TRANSLATE_NOOP("EntryPreviewPane", "Inference"),
        (
            QT_TRANSLATE_NOOP("EntryPreviewPane", "First compare asset and palette basename stems for exact equality, case-insensitively, with no minimum-length requirement. Check current-MIX/same-folder palettes before game-folder palettes."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "A SHP in cameo.mix uses cameo.pal when available."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Numbered loading-screen SHPs use ldscrna.pal for the A and B families, ldscrns.pal for the S family, and ldscrn.pal for other letter families. Named loading-screen SHPs first use a matching mpls<name>.pal palette when available, then mpls.pal. Exact matches in the current MIX or same folder take precedence."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "After exact basename and archive-context matches, a one-frame SHP with a 60 by 48 canvas is treated as a cameo and uses cameo.pal when available; this precedes prefix and similarity matching."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "For SHPs in ISO MIX archives, parse iso<theater> or iso<theater>md and use that theater's ISO palette; temp and snow are aliases for tem and sno. isogen and isogenmd use the configured theater; Auto uses tem. This follows exact basename matching and precedes prefix and similarity matching."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "For SHP assets in a named non-ISO theater MIX, infer the theater from the nearest matching archive name and use its unit palette. Recognized names include temperat, snow/snowmd, urban, desert/des, lunar/lun, and urbann/ubn. This follows exact basename matching and precedes prefix and similarity matching."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Built-in SHP UI families use their matching game palettes: arrow uses mousepal.pal; ebtn-dn/up use sdbtnanm.pal; pipbrd, pips/pips2, and progbar/progbar2/progbarm use sidebar.pal."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If there is no exact stem match, compare filename prefixes. A palette stem must contain at least {0} characters and prefix-match the asset stem; the longest match wins. Check current-MIX/same-folder palettes before game-folder palettes."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If no exact or prefix match applies, compare case-folded filename stems of current-MIX/same-folder palettes with difflib.SequenceMatcher.ratio. Choose the highest-scoring local palette only when its score is greater than {0:.0%}; break ties by case-insensitive palette name, source, then color values."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If no local similarity score is greater than {0:.0%}, compare game-directory palette stems with the same method and threshold. Break ties by case-insensitive palette name, source, then color values."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If neither similarity step matches, choose one local palette deterministically by case-insensitive palette name, source, then color values. Do not choose an unrelated game-directory palette at this step."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If inference finds no palette and no local palette is available, use grayscale."),
        ),
        detail_format_arguments=(
            (7, (_MIN_PALETTE_PREFIX_STEM_LENGTH,)),
            (8, (_MIN_PALETTE_NAME_SIMILARITY,)),
            (9, (_MIN_PALETTE_NAME_SIMILARITY,)),
        ),
    ),
    PaletteSelectionStage(
        "fallback",
        QT_TRANSLATE_NOOP("EntryPreviewPane", "Fallback"),
        (QT_TRANSLATE_NOOP("EntryPreviewPane", "Grayscale is always available and is selected when the earlier stages find no palette."),),
    ),
)

PALETTE_GROUPS = (
    ("fallback", QT_TRANSLATE_NOOP("EntryPreviewPane", "Fallback")),
    ("custom", QT_TRANSLATE_NOOP("EntryPreviewPane", "User Defined")),
    ("local", QT_TRANSLATE_NOOP("EntryPreviewPane", "Same Directory")),
    ("game", QT_TRANSLATE_NOOP("EntryPreviewPane", "Game Directory")),
)
PALETTE_USE_GROUPS = (
    ("building", QT_TRANSLATE_NOOP("EntryPreviewPane", "Buildings")),
    ("unit", QT_TRANSLATE_NOOP("EntryPreviewPane", "Units")),
    ("terrain", QT_TRANSLATE_NOOP("EntryPreviewPane", "Terrain")),
    ("animation", QT_TRANSLATE_NOOP("EntryPreviewPane", "Animations and Effects")),
    ("projectile", QT_TRANSLATE_NOOP("EntryPreviewPane", "Projectiles")),
    ("interface", QT_TRANSLATE_NOOP("EntryPreviewPane", "Interface and Cameos")),
    ("other", QT_TRANSLATE_NOOP("EntryPreviewPane", "Other or Unclassified")),
)


# @arch mix-browser.palette-library-rule model | en: Stores a user palette and the asset-name pattern that selects it | zh: 保存用户色盘及用于匹配资源名的规则
@dataclass(frozen=True)
class PaletteLibraryRule:
    path: Path
    asset_pattern: str = ""


# The persisted index is keyed only by path; explicit refresh is the only invalidation path.
_GAME_PALETTE_CACHE: dict[
    tuple[str, int],
    tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]],
] = {}
_GAME_PALETTE_INFLIGHT: dict[
    tuple[str, int],
    Future[tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]]],
] = {}
_GAME_PALETTE_GENERATIONS: dict[str, int] = {}
_GAME_PALETTE_SCHEDULED: set[str] = set()
_GAME_PALETTE_CACHE_LOCK = RLock()
_GAME_PALETTE_DISK_CACHE_VERSION = 10
_GAME_ART_RULE_INDEX_DISK_CACHE_VERSION = 1
_PALETTE_USE_CATEGORY_DISK_CACHE_VERSION = 1
_GAME_ART_RULE_INDEX_CACHE: dict[
    int,
    tuple[dict[str, dict[str, str]], _GameArtRuleIndex],
] = {}
_PALETTE_USE_CATEGORY_CACHE: dict[
    int,
    tuple[dict[str, dict[str, str]], dict[str, tuple[str, ...]]],
] = {}
_MAX_GAME_ART_RULE_INDEX_CACHE = 4
_PALETTE_USE_CATEGORY_ORDER = (
    "building",
    "unit",
    "terrain",
    "animation",
    "projectile",
    "interface",
)
_DEFAULT_PALETTE_USE_CATEGORIES: dict[str, frozenset[str]] = {
    "anim.pal": frozenset({"animation"}),
    "cameo.pal": frozenset({"interface"}),
    "mousepal.pal": frozenset({"interface"}),
    "sdbtnanm.pal": frozenset({"interface"}),
    "sidebar.pal": frozenset({"interface"}),
}
for _unit_palette, _iso_palette in _THEATER_SUFFIXES.values():
    _DEFAULT_PALETTE_USE_CATEGORIES[_unit_palette] = frozenset(
        {"building", "unit"}
    )
    _DEFAULT_PALETTE_USE_CATEGORIES[_iso_palette] = frozenset({"terrain"})


# @arch mix-browser.voxel-preview-model model | en: Holds VXL surface geometry, frame transforms, and per-frame bounds for preview rendering | zh: 保存 VXL 表面几何、逐帧变换及预览范围
@dataclass(frozen=True)
class VoxelModel:
    vertices: bytes
    vertex_count: int
    voxel_count: int
    limb_ranges: tuple[tuple[int, int], ...]
    frame_transforms: tuple[tuple[tuple[float, ...], ...], ...]
    has_hva: bool
    frame_bounds: tuple[tuple[float, float, float, float, float, float], ...] = ()

    @property
    def frame_count(self) -> int:
        return len(self.frame_transforms)


# @arch mix-browser.hva-animation model | en: Holds named HVA limb matrices grouped by animation frame | zh: 保存按动画帧分组的命名 HVA 部件矩阵
@dataclass(frozen=True)
class HvaAnimation:
    limb_names: tuple[str, ...]
    frames: tuple[tuple[tuple[float, ...], ...], ...]


@dataclass(frozen=True)
class EntryPreviewResult:
    kind: str
    message: str | None = None
    details: tuple[str, ...] = ()
    document: DocumentPreviewResult | None = None
    image: QImage | None = None
    frames: tuple[IndexedFrame, ...] = ()
    voxel_model: VoxelModel | None = None
    palettes: tuple[PaletteOption, ...] = ()
    palette: PaletteOption | None = None
    media_data: bytes = b""
    media_suffix: str = ""
    is_video: bool = False
    default_palette_index: int = 0
    dat_format: str = ""
    dat_records: tuple[DatRecord, ...] = ()
    is_shp: bool = False
    preview_notice: str | None = None


def load_entry_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    palette_directory: Path | None = None,
    *,
    palette_theater: str = "auto",
    xcc_names_enabled: bool = True,
    community_names_enabled: bool = False,
    palette_library: tuple[PaletteLibraryRule, ...] = (),
    include_game_palettes: bool = True,
    palette_context: tuple[str, ...] = (),
    cancellation_event: _PaletteCancellationSignal = None,
) -> EntryPreviewResult:
    _check_preview_cancellation(cancellation_event)
    if not is_previewable_file(entry.name or "", entry.file_type):
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "DocumentPreviewPane",
                "Document preview is not available for this file type.",
            ),
        )

    suffix = Path(entry.name or "").suffix.casefold()
    file_type = (entry.file_type or "").casefold()
    asset_type = suffix[1:] if suffix in _DIRECT_PREVIEW_SUFFIXES else file_type
    if asset_type == "mix":
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "MIX containers are browsed in their own tabs and have no standalone preview.",
            ),
        )
    effective_palette_directory = (
        palette_directory if include_game_palettes else None
    )

    if asset_type in {"shp", "shp-ts"}:
        result = _load_shp_preview(
            archive,
            entry,
            effective_palette_directory,
            palette_theater=palette_theater,
            xcc_names_enabled=xcc_names_enabled,
            community_names_enabled=community_names_enabled,
            palette_library=palette_library,
            palette_context=palette_context,
            cancellation_event=cancellation_event,
        )
        return _defer_game_palette_notice(
            result,
            palette_directory,
            include_game_palettes,
        )
    if asset_type == "pcx":
        return _load_pcx_preview(archive, entry, cancellation_event)
    if asset_type in {"vxl", "hva"}:
        result = _load_vxl_preview(
            archive,
            entry,
            effective_palette_directory,
            palette_theater=palette_theater,
            xcc_names_enabled=xcc_names_enabled,
            community_names_enabled=community_names_enabled,
            palette_library=palette_library,
            palette_context=palette_context,
            cancellation_event=cancellation_event,
        )
        return _defer_game_palette_notice(
            result,
            palette_directory,
            include_game_palettes,
        )
    if asset_type == "pal":
        return _load_palette_preview(archive, entry, cancellation_event)
    if asset_type == "dat":
        return _load_dat_preview(archive, entry, cancellation_event)
    if asset_type in {"wav", "bik", "bk2", "bink"}:
        return _load_media_preview(archive, entry, asset_type, cancellation_event)

    document = load_document_preview(
        archive,
        entry,
        cancellation_requested=_cancellation_callback(cancellation_event),
    )
    _check_preview_cancellation(cancellation_event)
    return EntryPreviewResult(
        "document",
        message=document.message,
        document=document,
    )


def _load_dat_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    _check_preview_cancellation(cancellation_event)
    if entry.size > _MAX_DAT_PREVIEW_BYTES:
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate("EntryPreviewPane", 'DAT preview is limited to 64 MiB.'),
        )
    data = _read_preview_mix_entry_bytes(
        archive,
        entry,
        max_bytes=_MAX_DAT_PREVIEW_BYTES,
        cancellation_event=cancellation_event,
    )
    if data is None:
        return EntryPreviewResult("message", message=QCoreApplication.translate("EntryPreviewPane", 'The DAT file could not be read.'))
    contents = parse_xcc_dat_contents(
        data,
        cancellation_requested=_cancellation_callback(cancellation_event),
    )
    _check_preview_cancellation(cancellation_event)
    if contents is None:
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate("EntryPreviewPane", 'This DAT format is not a supported XCC MIX name database.'),
        )
    return EntryPreviewResult(
        "dat",
        details=(QCoreApplication.translate("EntryPreviewPane", "{0:,} records").format(len(contents.records)),),
        dat_format=contents.format_name,
        dat_records=contents.records,
    )


def load_path_preview(
    path: Path,
    palette_directory: Path | None = None,
    *,
    palette_theater: str = "auto",
    xcc_names_enabled: bool = True,
    community_names_enabled: bool = False,
    palette_library: tuple[PaletteLibraryRule, ...] = (),
    include_game_palettes: bool = True,
    palette_context: tuple[str, ...] = (),
    cancellation_event: _PaletteCancellationSignal = None,
) -> EntryPreviewResult:
    _check_preview_cancellation(cancellation_event)
    if not is_previewable_file(path.name):
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "DocumentPreviewPane",
                "Document preview is not available for this file type.",
            ),
        )

    try:
        _check_preview_cancellation(cancellation_event)
        metadata = path.stat()
        if not path.is_file():
            return EntryPreviewResult("message", message=QCoreApplication.translate("EntryPreviewPane", 'This entry is not a regular file.'))
        with path.open("rb") as source:
            prefix = source.read(128)
        _check_preview_cancellation(cancellation_event)
    except OSError as exc:
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane", "The file could not be read: {0}"
            ).format(exc),
        )

    suffix = path.suffix[1:].upper() if path.suffix else ""
    file_type = (
        suffix
        if suffix in _DIRECT_PREVIEW_TYPES
        else detect_content_type(prefix, metadata.st_size) or suffix
    )
    entry = MixEntry(0, 0, metadata.st_size, path.name, file_type=file_type)
    archive = MixArchiveIndex(path, 0, (entry,), 0, metadata.st_size)
    result = load_entry_preview(
        archive,
        entry,
        palette_directory if include_game_palettes else None,
        palette_theater=palette_theater,
        xcc_names_enabled=xcc_names_enabled,
        community_names_enabled=community_names_enabled,
        palette_context=palette_context or tuple(path.parent.parts),
        cancellation_event=cancellation_event,
    )
    if result.kind in {"image", "model"} and file_type and file_type.casefold() in {
        "shp",
        "shp-ts",
        "vxl",
        "hva",
    }:
        sibling_palettes = _load_sibling_palettes(path, cancellation_event)
        palette_entry = (
            replace(entry, name=f"{path.stem}.vxl", file_type="VXL")
            if file_type.casefold() == "hva"
            else entry
        )
        result = _add_palette_sources(
            result,
            palette_entry,
            sibling_palettes=sibling_palettes,
            palette_directory=(
                palette_directory if include_game_palettes else None
            ),
            palette_theater=palette_theater,
            xcc_names_enabled=xcc_names_enabled,
            community_names_enabled=community_names_enabled,
            palette_library=palette_library,
            palette_context=palette_context or tuple(path.parent.parts),
            cancellation_event=cancellation_event,
        )
    return _defer_game_palette_notice(
        result,
        palette_directory,
        include_game_palettes,
    )


def _defer_game_palette_notice(
    result: EntryPreviewResult,
    palette_directory: Path | None,
    include_game_palettes: bool,
) -> EntryPreviewResult:
    if (
        include_game_palettes
        or palette_directory is None
        or result.kind not in {"image", "model"}
        or (not result.frames and result.voxel_model is None)
    ):
        return result
    if game_palette_catalog_is_ready_or_loading(palette_directory):
        if result.voxel_model is not None and result.message:
            return result
        return replace(result, message=None)
    checking_message = QCoreApplication.translate(
        "EntryPreviewPane", "Checking configured game palettes..."
    )
    if result.voxel_model is not None and result.message:
        checking_message = f"{result.message} {checking_message}"
    return replace(
        result,
        message=checking_message,
    )


# @arch mix-browser.archive-palette-enrichment service | en: Adds configured game palettes to a decoded MIX entry preview | zh: 为已解码的 MIX 条目预览补充游戏色盘
def load_entry_palette_update(
    result: EntryPreviewResult,
    archive: MixArchiveIndex,
    entry: MixEntry,
    palette_directory: Path,
    *,
    palette_theater: str = "auto",
    xcc_names_enabled: bool = True,
    community_names_enabled: bool = False,
    palette_library: tuple[PaletteLibraryRule, ...] = (),
    cancellation_event: Event | None = None,
    palette_context: tuple[str, ...] = (),
) -> EntryPreviewResult:
    if result.voxel_model is not None and Path(entry.name or "").suffix.casefold() == ".hva":
        companion = _find_voxel_companion(archive, entry, ".vxl", None)
        if isinstance(companion, MixEntry):
            entry = companion
    return _add_palette_sources(
        result,
        entry,
        archive=archive,
        palette_directory=palette_directory,
        palette_theater=palette_theater,
        xcc_names_enabled=xcc_names_enabled,
        community_names_enabled=community_names_enabled,
        palette_library=palette_library,
        cancellation_event=cancellation_event,
        palette_context=palette_context,
    )


# @arch mix-browser.directory-palette-enrichment service | en: Adds configured game palettes to a decoded directory preview | zh: 为已解码的目录文件预览补充游戏色盘
def load_path_palette_update(
    result: EntryPreviewResult,
    path: Path,
    entry: MixEntry,
    palette_directory: Path,
    *,
    palette_theater: str = "auto",
    xcc_names_enabled: bool = True,
    community_names_enabled: bool = False,
    palette_library: tuple[PaletteLibraryRule, ...] = (),
    cancellation_event: Event | None = None,
    palette_context: tuple[str, ...] = (),
) -> EntryPreviewResult:
    if result.voxel_model is not None and path.suffix.casefold() == ".hva":
        entry = replace(entry, name=f"{path.stem}.vxl", file_type="VXL")
    return _add_palette_sources(
        result,
        entry,
        sibling_palettes=_load_sibling_palettes(path, cancellation_event),
        palette_directory=palette_directory,
        palette_theater=palette_theater,
        xcc_names_enabled=xcc_names_enabled,
        community_names_enabled=community_names_enabled,
        palette_library=palette_library,
        cancellation_event=cancellation_event,
        palette_context=palette_context or tuple(path.parent.parts),
    )


def indexed_frame_image(
    frame: IndexedFrame,
    palette: PaletteOption,
    *,
    transparent_zero: bool = False,
    shadow_mask: bool = False,
) -> QImage:
    stride = (frame.width + 3) & ~3
    pixels = bytearray(stride * frame.height)
    for row in range(frame.height):
        start = row * frame.width
        pixels[row * stride : row * stride + frame.width] = frame.pixels[
            start : start + frame.width
        ]
    colors = list(palette.colors[:256])
    if len(colors) < 256:
        colors.extend(((0, 0, 0),) * (256 - len(colors)))
    color_table = [QColor(*color).rgba() for color in colors]
    if transparent_zero:
        color_table[0] = QColor(0, 0, 0, 0).rgba()
    if shadow_mask:
        color_table[1:] = [QColor(0, 0, 0, 128).rgba()] * 255
    image = QImage(
        pixels,
        frame.width,
        frame.height,
        stride,
        QImage.Format.Format_Indexed8,
    ).copy()
    image.setColorTable(color_table)
    return image


def decode_pcx(
    data: bytes,
    cancellation_event: _PaletteCancellationSignal = None,
) -> tuple[QImage, int, int]:
    _check_preview_cancellation(cancellation_event)
    if len(data) < 128 or data[0] != 0x0A or data[2] != 1:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The PCX header is invalid or unsupported.'))
    version = data[1]
    bits_per_plane = data[3]
    if version not in {0, 2, 3, 5} or bits_per_plane not in {1, 2, 4, 8}:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'This PCX version or bit depth is not supported.'))

    x_min, y_min, x_max, y_max = struct.unpack_from("<HHHH", data, 4)
    width = x_max - x_min + 1
    height = y_max - y_min + 1
    planes = data[65]
    bytes_per_line = struct.unpack_from("<H", data, 66)[0]
    if (
        width <= 0
        or height <= 0
        or width * height > _MAX_IMAGE_PIXELS
        or planes not in {1, 2, 3, 4}
        or bytes_per_line < (width * bits_per_plane + 7) // 8
    ):
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The PCX image dimensions or plane layout are invalid.'))
    if bits_per_plane == 8 and planes not in {1, 3}:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'Only indexed and RGB 8-bit PCX images are supported.'))

    pixel_bytes_per_row = bytes_per_line * planes
    decoded_size = pixel_bytes_per_row * height
    if decoded_size > _MAX_IMAGE_PIXELS * 4:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The decoded PCX image exceeds the preview limit.'))

    palette_marker = len(data) - 769 if bits_per_plane == 8 and planes == 1 else len(data)
    if palette_marker >= 128 and data[palette_marker : palette_marker + 1] == b"\x0c":
        encoded_end = palette_marker
        extended_palette = data[palette_marker + 1 : palette_marker + 769]
    else:
        encoded_end = len(data)
        extended_palette = b""

    raster = bytearray(decoded_size)
    input_offset = 128
    output_offset = 0
    next_cancellation_check = 64 * 1024
    while output_offset < decoded_size:
        if output_offset >= next_cancellation_check:
            _check_preview_cancellation(cancellation_event)
            next_cancellation_check = output_offset + 64 * 1024
        if input_offset >= encoded_end:
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The PCX image data is incomplete.'))
        value = data[input_offset]
        input_offset += 1
        if value & 0xC0 == 0xC0:
            count = value & 0x3F
            if count == 0 or input_offset >= encoded_end:
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The PCX run-length stream is invalid.'))
            value = data[input_offset]
            input_offset += 1
        else:
            count = 1
        if output_offset + count > decoded_size:
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The PCX run-length stream exceeds the image dimensions.'))
        raster[output_offset : output_offset + count] = bytes((value,)) * count
        output_offset += count

    if bits_per_plane == 8 and planes == 3:
        stride = width * 4
        rgba = bytearray(stride * height)
        for y in range(height):
            if y & 0x1F == 0:
                _check_preview_cancellation(cancellation_event)
            source = y * pixel_bytes_per_row
            target = y * stride
            red = raster[source : source + bytes_per_line]
            green = raster[source + bytes_per_line : source + bytes_per_line * 2]
            blue = raster[source + bytes_per_line * 2 : source + bytes_per_line * 3]
            for x in range(width):
                offset = target + x * 4
                rgba[offset : offset + 4] = bytes((red[x], green[x], blue[x], 255))
        image = QImage(rgba, width, height, stride, QImage.Format.Format_RGBA8888).copy()
        return image, width, height

    if extended_palette:
        palette_colors = _rgb_triplets(extended_palette[:768])
    else:
        palette_colors = _rgb_triplets(data[16:64])[:16]
    palette = _palette_with_fallback(palette_colors, "PCX palette")
    index_stride = (width + 3) & ~3
    indexes = bytearray(index_stride * height)
    for y in range(height):
        if y & 0x1F == 0:
            _check_preview_cancellation(cancellation_event)
        row_start = y * pixel_bytes_per_row
        for x in range(width):
            if bits_per_plane == 8:
                index = raster[row_start + x]
            else:
                value_mask = (1 << bits_per_plane) - 1
                packed_offset = x * bits_per_plane
                byte_offset = packed_offset // 8
                bit_shift = 8 - bits_per_plane - (packed_offset % 8)
                index = 0
                for plane in range(planes):
                    component = (raster[row_start + plane * bytes_per_line + byte_offset] >> bit_shift) & value_mask
                    index |= component << (plane * bits_per_plane)
            indexes[y * index_stride + x] = index

    compact_indexes = bytearray(width * height)
    for y in range(height):
        if y & 0x1F == 0:
            _check_preview_cancellation(cancellation_event)
        compact_indexes[y * width : (y + 1) * width] = indexes[
            y * index_stride : y * index_stride + width
        ]
    indexed = IndexedFrame(width, height, bytes(compact_indexes))
    image = indexed_frame_image(indexed, palette)
    return image, width, height


def decode_westwood_palette(data: bytes) -> tuple[tuple[int, int, int], ...]:
    if data.startswith(b"JASC-PAL"):
        lines = data.decode("ascii", errors="strict").replace("\r", "").split("\n")
        if len(lines) < 3 or lines[1].strip() not in {"0100", "0101"}:
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The JASC palette header is invalid.'))
        count = int(lines[2].strip())
        if not 1 <= count <= 256 or len(lines) < 3 + count:
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The JASC palette color count is invalid.'))
        colors = []
        for line in lines[3 : 3 + count]:
            channels = tuple(int(value) for value in line.split())
            if len(channels) != 3 or any(value < 0 or value > 255 for value in channels):
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A JASC palette color is invalid.'))
            colors.append(channels)
        return tuple(colors)

    if data.startswith(b"RIFF") and len(data) >= 16 and data[8:12] == b"PAL ":
        offset = 12
        while offset + 8 <= len(data):
            chunk_id = data[offset : offset + 4]
            chunk_size = struct.unpack_from("<I", data, offset + 4)[0]
            start = offset + 8
            end = start + chunk_size
            if end > len(data):
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The RIFF palette chunk is incomplete.'))
            if chunk_id == b"data":
                chunk = data[start:end]
                if len(chunk) < 4 or struct.unpack_from("<H", chunk, 0)[0] != 0x0300:
                    raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The RIFF palette header is invalid.'))
                count = struct.unpack_from("<H", chunk, 2)[0]
                if not 1 <= count <= 256 or len(chunk) < 4 + count * 4:
                    raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The RIFF palette color count is invalid.'))
                return tuple(
                    tuple(chunk[4 + index * 4 : 7 + index * 4])
                    for index in range(count)
                )
            offset = end + (chunk_size & 1)
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The RIFF palette has no data chunk.'))

    if len(data) == 768:
        values = tuple(data)
        scale = 4 if max(values, default=0) <= 63 else 1
        return tuple(
            tuple(
                (values[index + channel] * 255 // 63)
                if scale == 4
                else values[index + channel]
                for channel in range(3)
            )
            for index in range(0, 768, 3)
        )
    raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'Only Westwood raw, JASC, and RIFF PAL palettes are supported.'))


# @arch mix-browser-shp-ts-decoder utility | en: Decodes TS/RA2 SHP animation frames | zh: 解码 TS/RA2 SHP 动画帧
def decode_shp_ts(
    data: bytes,
    cancellation_event: _PaletteCancellationSignal = None,
) -> tuple[int, int, tuple[IndexedFrame, ...]]:
    _check_preview_cancellation(cancellation_event)
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != 0:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The file is not a supported TS/RA2 SHP sprite.'))
    canvas_width, canvas_height, frame_count = struct.unpack_from("<HHH", data, 2)
    if (
        not 1 <= frame_count <= _MAX_SHP_FRAMES
        or not 1 <= canvas_width <= 8192
        or not 1 <= canvas_height <= 8192
        or canvas_width * canvas_height * frame_count > _MAX_IMAGE_PIXELS
    ):
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The SHP frame table or dimensions exceed the preview limit.'))
    table_end = 8 + frame_count * 24
    if table_end > len(data):
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The SHP frame table is incomplete.'))

    headers: list[tuple[int, int, int, int, int, int]] = []
    for index in range(frame_count):
        _check_preview_cancellation(cancellation_event)
        offset = 8 + index * 24
        x, y, width, height = struct.unpack_from("<HHHH", data, offset)
        compression = data[offset + 8]
        frame_offset = struct.unpack_from("<I", data, offset + 20)[0]
        empty_frame = width == 0 and height == 0 and frame_offset == 0
        if (
            (compression > 3 and not empty_frame)
            or width > 8192
            or height > 8192
        ):
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The SHP frame header uses unsupported values.'))
        if frame_offset and not table_end <= frame_offset < len(data):
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A SHP frame offset extends beyond the sprite data.'))
        headers.append((x, y, width, height, compression, frame_offset))

    sorted_offsets = sorted({header[5] for header in headers if header[5]})
    next_offsets = {
        offset: sorted_offsets[index + 1] if index + 1 < len(sorted_offsets) else len(data)
        for index, offset in enumerate(sorted_offsets)
    }
    frames = []
    total_pixels = 0
    for x, y, width, height, compression, frame_offset in headers:
        _check_preview_cancellation(cancellation_event)
        if not frame_offset or width == 0 or height == 0:
            frames.append(
                IndexedFrame(
                    canvas_width,
                    canvas_height,
                    bytes(canvas_width * canvas_height),
                    is_empty=True,
                )
            )
            total_pixels += canvas_width * canvas_height
            continue
        total_pixels += canvas_width * canvas_height
        if total_pixels > _MAX_IMAGE_PIXELS:
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The SHP animation exceeds the preview memory limit.'))
        frame_end = next_offsets[frame_offset]
        frame_data = memoryview(data)[frame_offset:frame_end]
        frame_pixels = bytearray(width * height)
        cursor = 0
        for row in range(height):
            if row & 0x1F == 0:
                _check_preview_cancellation(cancellation_event)
            row_start = row * width
            if compression in {0, 1}:
                if cursor + width > len(frame_data):
                    raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'An uncompressed SHP frame is incomplete.'))
                frame_pixels[row_start : row_start + width] = frame_data[cursor : cursor + width]
                cursor += width
                continue

            if cursor + 2 > len(frame_data):
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A compressed SHP scanline header is incomplete.'))
            scanline_size = struct.unpack_from("<H", frame_data, cursor)[0]
            cursor += 2
            encoded_size = scanline_size - 2
            if encoded_size < 0 or cursor + encoded_size > len(frame_data):
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A compressed SHP scanline exceeds its frame range.'))
            encoded = frame_data[cursor : cursor + encoded_size]
            cursor += encoded_size
            if compression == 2:
                if len(encoded) != width:
                    raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A compressed SHP scanline has an unexpected width.'))
                frame_pixels[row_start : row_start + width] = encoded
                continue

            output = 0
            source = 0
            while source < len(encoded) and output < width:
                value = encoded[source]
                source += 1
                if value == 0:
                    if source >= len(encoded):
                        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A SHP zero-run is incomplete.'))
                    count = encoded[source]
                    source += 1
                    run_length = count or 1
                    # Pixels beyond the declared scanline are transparent and invisible.
                    output += min(run_length, width - output)
                else:
                    frame_pixels[row_start + output] = value
                    output += 1
            if output != width:
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A compressed SHP scanline does not fill its frame width.'))

        canvas = bytearray(canvas_width * canvas_height)
        copy_width = max(0, min(width, canvas_width - x))
        copy_height = max(0, min(height, canvas_height - y))
        for row in range(copy_height):
            if row & 0x1F == 0:
                _check_preview_cancellation(cancellation_event)
            source_start = row * width
            target_start = (y + row) * canvas_width + x
            canvas[target_start : target_start + copy_width] = frame_pixels[
                source_start : source_start + copy_width
            ]
        frames.append(IndexedFrame(canvas_width, canvas_height, bytes(canvas)))
    return canvas_width, canvas_height, tuple(frames)


# @arch mix-browser.hva-decoder utility | en: Decodes bounded HVA frame matrices and named limb sections | zh: 解码受限大小的 HVA 帧矩阵与命名部件区段
def decode_hva(
    data: bytes,
    cancellation_event: _PaletteCancellationSignal = None,
) -> HvaAnimation:
    _check_preview_cancellation(cancellation_event)
    if len(data) < 24:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", "The HVA header is invalid."))
    frame_count, limb_count = struct.unpack_from("<II", data, 16)
    if not 1 <= frame_count <= _MAX_HVA_FRAMES or not 1 <= limb_count <= _MAX_VXL_LIMBS:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", "The HVA frame or limb count exceeds the preview limit."))
    names_start = 24
    names_end = names_start + limb_count * 16
    matrix_size = frame_count * limb_count * 48
    expected_size = names_end + matrix_size
    if expected_size > len(data) or expected_size > _MAX_HVA_BYTES:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", "The HVA transform table is incomplete or too large."))

    limb_names = tuple(
        data[offset : offset + 16]
        .split(b"\0", 1)[0]
        .decode("ascii", errors="replace")
        .strip()
        for offset in range(names_start, names_end, 16)
    )
    if any(not name for name in limb_names) or len({name.casefold() for name in limb_names}) != limb_count:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", "The HVA limb names are invalid or duplicated."))

    frames: list[tuple[tuple[float, ...], ...]] = []
    offset = names_end
    for _frame in range(frame_count):
        _check_preview_cancellation(cancellation_event)
        frame_matrices = []
        for _limb in range(limb_count):
            matrix = struct.unpack_from("<12f", data, offset)
            offset += 48
            if not all(math.isfinite(value) for value in matrix):
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", "An HVA transform contains invalid values."))
            determinant = (
                matrix[0] * (matrix[5] * matrix[10] - matrix[6] * matrix[9])
                - matrix[1] * (matrix[4] * matrix[10] - matrix[6] * matrix[8])
                + matrix[2] * (matrix[4] * matrix[9] - matrix[5] * matrix[8])
            )
            linear_scale = max(abs(matrix[index]) for index in (0, 1, 2, 4, 5, 6, 8, 9, 10))
            if linear_scale == 0 or abs(determinant) <= 1e-8 * linear_scale**3:
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", "An HVA transform is not invertible."))
            frame_matrices.append(tuple(matrix))
        frames.append(tuple(frame_matrices))
    return HvaAnimation(limb_names, tuple(frames))


def _apply_hva_transform(
    matrix: tuple[float, ...],
    point: tuple[float, float, float],
) -> tuple[float, float, float]:
    x, y, z = point
    return (
        matrix[0] * x + matrix[1] * y + matrix[2] * z + matrix[3],
        matrix[4] * x + matrix[5] * y + matrix[6] * z + matrix[7],
        matrix[8] * x + matrix[9] * y + matrix[10] * z + matrix[11],
    )


def _centered_hva_transform(
    matrix: tuple[float, ...],
    center: tuple[float, float, float],
) -> tuple[float, ...]:
    return (
        matrix[0],
        matrix[1],
        matrix[2],
        matrix[3] - center[0],
        matrix[4],
        matrix[5],
        matrix[6],
        matrix[7] - center[1],
        matrix[8],
        matrix[9],
        matrix[10],
        matrix[11] - center[2],
        0.0,
        0.0,
        0.0,
        1.0,
    )


def decode_vxl(
    data: bytes,
    hva_data: bytes | None = None,
    cancellation_event: _PaletteCancellationSignal = None,
) -> VoxelModel:
    _check_preview_cancellation(cancellation_event)
    if len(data) < _VXL_FIXED_HEADER_SIZE or not data[:16].startswith(b"Voxel Animation"):
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The VXL header is invalid.'))
    limb_count = struct.unpack_from("<I", data, 20)[0]
    body_size = struct.unpack_from("<I", data, 28)[0]
    if not 1 <= limb_count <= _MAX_VXL_LIMBS:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The VXL limb count exceeds the preview limit.'))

    limb_headers_end = _VXL_FIXED_HEADER_SIZE + limb_count * _VXL_LIMB_HEADER_SIZE
    body_end = limb_headers_end + body_size
    footer_end = body_end + limb_count * _VXL_LIMB_FOOTER_SIZE
    if limb_headers_end > len(data) or footer_end > len(data):
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The VXL section table is incomplete.'))

    face_specs = (
        ((1, 0, 0), (1.0, 0.0, 0.0), ((1, -1, -1), (1, 1, -1), (1, 1, 1), (1, -1, 1))),
        ((-1, 0, 0), (-1.0, 0.0, 0.0), ((-1, 1, -1), (-1, -1, -1), (-1, -1, 1), (-1, 1, 1))),
        ((0, 1, 0), (0.0, 1.0, 0.0), ((1, 1, -1), (-1, 1, -1), (-1, 1, 1), (1, 1, 1))),
        ((0, -1, 0), (0.0, -1.0, 0.0), ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1))),
        ((0, 0, 1), (0.0, 0.0, 1.0), ((-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1))),
        ((0, 0, -1), (0.0, 0.0, -1.0), ((-1, 1, -1), (1, 1, -1), (1, -1, -1), (-1, -1, -1))),
    )
    triangle_vertices = (0, 1, 2, 0, 2, 3)
    limb_records: list[
        tuple[
            str,
            tuple[tuple[float, float, float], tuple[float, float, float]] | None,
            tuple[float, float, float],
        ]
    ] = []
    voxel_count = 0
    face_count = 0
    vertices = array("f")
    limb_ranges: list[tuple[int, int]] = []

    for limb_index in range(limb_count):
        _check_preview_cancellation(cancellation_event)
        header = _VXL_FIXED_HEADER_SIZE + limb_index * _VXL_LIMB_HEADER_SIZE
        limb_name = (
            data[header : header + 16]
            .split(b"\0", 1)[0]
            .decode("ascii", errors="replace")
            .strip()
        )
        footer = body_end + limb_index * _VXL_LIMB_FOOTER_SIZE
        limb_offset = struct.unpack_from("<I", data, footer)[0]
        scale = struct.unpack_from("<f", data, footer + 12)[0]
        bounds = struct.unpack_from("<6f", data, footer + 64)
        size_x, size_y, size_z = data[footer + 88 : footer + 91]
        origin = (0.0, 0.0, 0.0)
        voxel_size = (1.0, 1.0, 1.0)
        safe_scale = scale if 0.001 <= abs(scale) <= 1000 else 1.0
        limb_points: list[tuple[int, int, int, int]] = []
        limb_bounds: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None

        columns = size_x * size_y
        if size_x and size_y and size_z and columns <= _MAX_VXL_VOXELS:
            table = limb_headers_end + limb_offset
            voxel_data = table + columns * 8
            if table < limb_headers_end or voxel_data > body_end:
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A VXL limb data offset is invalid.'))
            starts = struct.unpack_from(f"<{columns}i", data, table)
            ends = struct.unpack_from(f"<{columns}i", data, table + columns * 4)
            for column, (relative_start, relative_end) in enumerate(zip(starts, ends, strict=True)):
                _check_preview_cancellation(cancellation_event)
                if relative_start == -1:
                    continue
                if relative_start < 0 or relative_end < relative_start or voxel_data + relative_end >= body_end:
                    raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A VXL column span is outside the limb data range.'))
                cursor = voxel_data + relative_start
                end = voxel_data + relative_end + 1
                z = 0
                x = column % size_x
                y = column // size_x
                while z < size_z and cursor < end:
                    if cursor + 2 > end:
                        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A VXL voxel span header is incomplete.'))
                    skip = data[cursor]
                    count = data[cursor + 1]
                    cursor += 2
                    z += skip
                    if z > size_z or z + count > size_z or cursor + count * 2 + 1 > end:
                        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A VXL voxel span is malformed.'))
                    for _ in range(count):
                        color = data[cursor]
                        cursor += 2
                        limb_points.append((x, y, z, color))
                        z += 1
                    duplicate_count = data[cursor]
                    cursor += 1
                    if duplicate_count != count:
                        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A VXL span length marker does not match its data.'))
                if cursor != end:
                    raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'A VXL column ended before its declared height.'))

            voxel_count += len(limb_points)
            if voxel_count > _MAX_VXL_VOXELS:
                raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The VXL model exceeds the preview voxel limit.'))
            min_x, min_y, min_z, max_x, max_y, max_z = bounds
            extents = (max_x - min_x, max_y - min_y, max_z - min_z)
            valid_bounds = all(math.isfinite(value) and value > 0 for value in extents)
            if valid_bounds:
                origin = (min_x, min_y, min_z)
                voxel_size = tuple(extents[axis] / (size_x, size_y, size_z)[axis] for axis in range(3))

            occupied = set()
            for point_index, (x, y, z, _color) in enumerate(limb_points):
                if point_index & 0x3FF == 0:
                    _check_preview_cancellation(cancellation_event)
                occupied.add((x, y, z))
            first_vertex = len(vertices) // 7
            normal_sign = -1.0 if safe_scale < 0 else 1.0
            limb_min = [float("inf"), float("inf"), float("inf")]
            limb_max = [float("-inf"), float("-inf"), float("-inf")]
            for point_index, (x, y, z, color) in enumerate(limb_points):
                if point_index & 0x3FF == 0:
                    _check_preview_cancellation(cancellation_event)
                coordinates = (x, y, z)
                center = tuple(
                    (origin[axis] + coordinates[axis] + 0.5) * safe_scale
                    for axis in range(3)
                )
                half_size = abs(safe_scale) * 0.5
                half_sizes = (half_size, half_size, half_size)
                for axis in range(3):
                    limb_min[axis] = min(limb_min[axis], center[axis] - half_sizes[axis])
                    limb_max[axis] = max(limb_max[axis], center[axis] + half_sizes[axis])
                for neighbor, normal, corners in face_specs:
                    if (x + neighbor[0], y + neighbor[1], z + neighbor[2]) in occupied:
                        continue
                    face_count += 1
                    if face_count > _MAX_VXL_SURFACE_FACES:
                        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The VXL model surface exceeds the preview mesh limit.'))
                    for corner_index in triangle_vertices:
                        corner = corners[corner_index]
                        vertices.extend(
                            (
                                center[0] + corner[0] * half_sizes[0],
                                center[1] + corner[1] * half_sizes[1],
                                center[2] + corner[2] * half_sizes[2],
                                normal[0] * normal_sign,
                                normal[1] * normal_sign,
                                normal[2] * normal_sign,
                                float(color),
                            )
                        )
            vertex_count = len(vertices) // 7 - first_vertex
            limb_ranges.append((first_vertex, vertex_count))
            if limb_points:
                limb_bounds = (tuple(limb_min), tuple(limb_max))
        else:
            limb_ranges.append((len(vertices) // 7, 0))

        limb_records.append(
            (
                limb_name,
                limb_bounds,
                tuple(
                    safe_scale * safe_scale * voxel_size[axis]
                    for axis in range(3)
                ),
            )
        )

    if not voxel_count or not face_count:
        raise ValueError(QCoreApplication.translate("EntryPreviewPane", 'The VXL file contains no renderable voxel surfaces.'))

    hva = decode_hva(hva_data, cancellation_event) if hva_data is not None else None
    if hva is not None:
        vxl_names = tuple(name for name, _bounds, _translation_scale in limb_records)
        name_to_hva_index = {name.casefold(): index for index, name in enumerate(hva.limb_names)}
        if (
            len(hva.limb_names) != limb_count
            or any(not name or name.casefold() not in name_to_hva_index for name in vxl_names)
            or len({name.casefold() for name in vxl_names}) != limb_count
        ):
            raise ValueError(QCoreApplication.translate("EntryPreviewPane", "The HVA limb names do not match the VXL model."))
        hva_frames = tuple(
            tuple(frame[name_to_hva_index[name.casefold()]] for name in vxl_names)
            for frame in hva.frames
        )
    else:
        identity = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        hva_frames = (tuple(identity for _ in range(limb_count)),)

    # The engine converts HVA offsets by voxel pitch, then applies the limb
    # scale to the whole transform; mesh vertices already include that scale.
    scaled_hva_frames = tuple(
        tuple(
            tuple(
                value * limb_records[limb_index][2][value_index // 4]
                if value_index in (3, 7, 11)
                else value
                for value_index, value in enumerate(matrix)
            )
            for limb_index, matrix in enumerate(frame)
        )
        for frame in hva_frames
    )

    transformed_min = [float("inf"), float("inf"), float("inf")]
    transformed_max = [float("-inf"), float("-inf"), float("-inf")]
    frame_bounds: list[tuple[float, float, float, float, float, float]] = []
    for frame in scaled_hva_frames:
        _check_preview_cancellation(cancellation_event)
        frame_min = [float("inf"), float("inf"), float("inf")]
        frame_max = [float("-inf"), float("-inf"), float("-inf")]
        for limb_index, (_name, limb_bounds, _translation_scale) in enumerate(limb_records):
            if limb_bounds is None:
                continue
            lower, upper = limb_bounds
            matrix = frame[limb_index]
            for corner_mask in range(8):
                corner = tuple(
                    upper[axis] if corner_mask & (1 << axis) else lower[axis]
                    for axis in range(3)
                )
                transformed = _apply_hva_transform(matrix, corner)
                if not all(math.isfinite(value) for value in transformed):
                    raise ValueError(QCoreApplication.translate("EntryPreviewPane", "An HVA transform contains invalid values."))
                for axis in range(3):
                    transformed_min[axis] = min(transformed_min[axis], transformed[axis])
                    transformed_max[axis] = max(transformed_max[axis], transformed[axis])
                    frame_min[axis] = min(frame_min[axis], transformed[axis])
                    frame_max[axis] = max(frame_max[axis], transformed[axis])
        frame_bounds.append((*frame_min, *frame_max))

    model_center = tuple(
        (transformed_min[axis] + transformed_max[axis]) * 0.5
        for axis in range(3)
    )
    centered_frames = tuple(
        tuple(
            _centered_hva_transform(matrix, model_center)
            for matrix in frame
        )
        for frame in scaled_hva_frames
    )
    centered_bounds = tuple(
        tuple(
            value - model_center[axis % 3]
            for axis, value in enumerate(bounds)
        )
        for bounds in frame_bounds
    )
    return VoxelModel(
        vertices.tobytes(),
        len(vertices) // 7,
        voxel_count,
        tuple(limb_ranges),
        centered_frames,
        hva is not None,
        centered_bounds,
    )


def _load_shp_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    palette_directory: Path | None,
    *,
    palette_theater: str,
    xcc_names_enabled: bool,
    community_names_enabled: bool,
    palette_library: tuple[PaletteLibraryRule, ...],
    palette_context: tuple[str, ...],
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    data = _read_preview_mix_entry_bytes(
        archive,
        entry,
        max_bytes=_MAX_IMAGE_BYTES,
        cancellation_event=cancellation_event,
    )
    if data is None:
        return EntryPreviewResult("message", message=QCoreApplication.translate("EntryPreviewPane", 'The SHP sprite is too large or could not be read.'))
    try:
        canvas_width, canvas_height, frames = decode_shp_ts(data, cancellation_event)
    except (ValueError, struct.error) as exc:
        return EntryPreviewResult("message", message=str(exc))
    result = EntryPreviewResult(
        "image",
        details=(
            QCoreApplication.translate(
                "EntryPreviewPane", "SHP animation | {0} x {1} | {2} frames"
            ).format(canvas_width, canvas_height, len(frames)),
        ),
        frames=frames,
        is_shp=True,
    )
    return _add_palette_sources(
        result,
        entry,
        archive=archive,
        palette_directory=palette_directory,
        palette_theater=palette_theater,
        xcc_names_enabled=xcc_names_enabled,
        community_names_enabled=community_names_enabled,
        palette_library=palette_library,
        palette_context=palette_context,
        cancellation_event=cancellation_event,
    )


def _load_pcx_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    data = _read_preview_mix_entry_bytes(
        archive,
        entry,
        max_bytes=_MAX_IMAGE_BYTES,
        cancellation_event=cancellation_event,
    )
    if data is None:
        return EntryPreviewResult("message", message=QCoreApplication.translate("EntryPreviewPane", 'The PCX image is too large or could not be read.'))
    try:
        image, width, height = decode_pcx(data, cancellation_event)
    except (ValueError, struct.error) as exc:
        return EntryPreviewResult("message", message=str(exc))
    return EntryPreviewResult(
        "image",
        details=(
            QCoreApplication.translate("EntryPreviewPane", "PCX image | {0} x {1}").format(width, height),
        ),
        image=image,
    )


def _load_palette_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    data = _read_preview_mix_entry_bytes(
        archive,
        entry,
        max_bytes=64 * 1024,
        cancellation_event=cancellation_event,
    )
    if data is None:
        return EntryPreviewResult("message", message=QCoreApplication.translate("EntryPreviewPane", 'The PAL file could not be read.'))
    try:
        colors = decode_westwood_palette(data)
    except (UnicodeError, ValueError, struct.error) as exc:
        return EntryPreviewResult("message", message=str(exc))
    option = PaletteOption(
        entry.name or QCoreApplication.translate("EntryPreviewPane", "PAL palette"),
        _pad_colors(colors),
        len(colors),
    )
    return EntryPreviewResult(
        "palette",
        details=(
            QCoreApplication.translate("EntryPreviewPane", "Palette | {0} colors").format(len(colors)),
        ),
        palette=option,
    )


def _load_vxl_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    palette_directory: Path | None,
    *,
    palette_theater: str,
    xcc_names_enabled: bool,
    community_names_enabled: bool,
    palette_library: tuple[PaletteLibraryRule, ...],
    palette_context: tuple[str, ...],
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    _check_preview_cancellation(cancellation_event)
    requested_suffix = Path(entry.name or "").suffix.casefold()
    loose_source = _loose_asset_source(archive, entry)
    if requested_suffix == ".hva":
        vxl_source = _find_voxel_companion(archive, entry, ".vxl", loose_source)
        if vxl_source is None:
            return EntryPreviewResult(
                "message",
                message=QCoreApplication.translate(
                    "EntryPreviewPane",
                    "A matching VXL model was not found in the same source as this HVA file.",
                ),
            )
        data = _read_voxel_source(
            archive,
            vxl_source,
            _MAX_IMAGE_BYTES,
            cancellation_event,
        )
        hva_data = _read_voxel_source(
            archive,
            entry if loose_source is None else loose_source,
            _MAX_HVA_BYTES,
            cancellation_event,
        )
        if hva_data is None:
            return EntryPreviewResult(
                "message",
                message=QCoreApplication.translate(
                    "EntryPreviewPane",
                    "The HVA file is too large or could not be read.",
                ),
            )
        voxel_entry = (
            vxl_source
            if isinstance(vxl_source, MixEntry)
            else replace(entry, name=vxl_source.name, file_type="VXL")
        )
    else:
        data = _read_preview_mix_entry_bytes(
            archive,
            entry,
            max_bytes=_MAX_IMAGE_BYTES,
            cancellation_event=cancellation_event,
        )
        hva_data = None
        voxel_entry = entry
    if data is None:
        return EntryPreviewResult("message", message=QCoreApplication.translate("EntryPreviewPane", 'The VXL model is too large or could not be read.'))
    notice = None
    if requested_suffix == ".hva" and hva_data is None:
        notice = QCoreApplication.translate(
            "EntryPreviewPane",
            "No matching HVA file was found or could be read; showing static VXL geometry.",
        )
    try:
        model = decode_vxl(data, hva_data, cancellation_event)
    except (ValueError, struct.error, OverflowError) as exc:
        return EntryPreviewResult("message", message=str(exc))
    if requested_suffix == ".hva" and hva_data is None:
        notice = QCoreApplication.translate(
            "EntryPreviewPane",
            "The HVA file is too large or could not be read; showing static VXL geometry.",
        )
    if model.has_hva:
        details = (
            QCoreApplication.translate(
                "EntryPreviewPane",
                "HVA pose preview (paired VXL) | {0:,} voxels | {1:,} frames",
            ).format(model.voxel_count, model.frame_count),
        )
    else:
        details = (
            QCoreApplication.translate("EntryPreviewPane", "VXL model | {0:,} voxels").format(model.voxel_count),
        )
    result = EntryPreviewResult(
        "model",
        preview_notice=notice,
        details=details,
        voxel_model=model,
    )
    return _add_palette_sources(
        result,
        voxel_entry,
        archive=archive,
        palette_directory=palette_directory,
        palette_theater=palette_theater,
        xcc_names_enabled=xcc_names_enabled,
        community_names_enabled=community_names_enabled,
        palette_library=palette_library,
        palette_context=palette_context,
        cancellation_event=cancellation_event,
    )


def _loose_asset_source(
    archive: MixArchiveIndex,
    entry: MixEntry,
) -> Path | None:
    path = archive.path
    if path.suffix.casefold() not in {".vxl", ".hva"} or path.name.casefold() != (entry.name or "").casefold():
        return None
    try:
        stat = path.stat()
    except OSError:
        return None
    if (
        archive.data_start == 0
        and archive.source_offset == 0
        and archive.source_size == stat.st_size
        and entry.offset == 0
        and entry.size == stat.st_size
    ):
        return path
    return None


def _find_voxel_companion(
    archive: MixArchiveIndex,
    entry: MixEntry,
    suffix: str,
    loose_source: Path | None,
) -> MixEntry | Path | None:
    target_name = f"{Path(entry.name or '').stem}{suffix}"
    if loose_source is not None:
        try:
            matches = tuple(
                candidate
                for candidate in loose_source.parent.iterdir()
                if candidate.name.casefold() == target_name.casefold()
                and candidate.is_file()
            )
        except OSError:
            return None
        return matches[0] if len(matches) == 1 else None
    matches = tuple(
        candidate
        for candidate in archive.entries
        if candidate.file_id != entry.file_id
        and candidate.name is not None
        and candidate.name.casefold() == target_name.casefold()
    )
    return matches[0] if len(matches) == 1 else None


def _read_voxel_source(
    archive: MixArchiveIndex,
    source: MixEntry | Path,
    max_bytes: int,
    cancellation_event: _PaletteCancellationSignal,
) -> bytes | None:
    if isinstance(source, MixEntry):
        return _read_preview_mix_entry_bytes(
            archive,
            source,
            max_bytes=max_bytes,
            cancellation_event=cancellation_event,
        )
    return _read_preview_path_bytes(
        source,
        max_bytes=max_bytes,
        cancellation_event=cancellation_event,
    )


def _load_media_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    asset_type: str,
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    data = _read_preview_mix_entry_bytes(
        archive,
        entry,
        max_bytes=_MAX_MEDIA_BYTES,
        cancellation_event=cancellation_event,
    )
    if data is None:
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The {0} file is too large for the in-memory media preview or could not be read.",
            ).format(asset_type.upper()),
        )
    is_video = asset_type in {"bik", "bk2", "bink"}
    details = [
        QCoreApplication.translate("EntryPreviewPane", "Bink video")
        if is_video
        else QCoreApplication.translate("EntryPreviewPane", "WAV audio")
    ]
    if not is_video:
        try:
            with wave.open(io.BytesIO(data), "rb") as source:
                channels = source.getnchannels()
                rate = source.getframerate()
                duration = source.getnframes() / rate if rate else 0
                details.append(
                    QCoreApplication.translate(
                        "EntryPreviewPane", "{0} channels | {1:,} Hz | {2:.1f} s"
                    ).format(channels, rate, duration)
                )
        except (wave.Error, EOFError):
            details.append(
                QCoreApplication.translate("EntryPreviewPane", "Audio details unavailable")
            )
    return EntryPreviewResult(
        "media",
        details=tuple(details),
        media_data=data,
        media_suffix=(".bk2" if asset_type == "bk2" else ".bik") if is_video else ".wav",
        is_video=is_video,
    )


def _load_archive_palettes(
    archive: MixArchiveIndex,
    current_entry: MixEntry,
    cancellation_event: _PaletteCancellationSignal = None,
) -> tuple[PaletteOption, ...]:
    palettes = []
    for entry in archive.entries:
        _check_preview_cancellation(cancellation_event)
        if entry.file_id == current_entry.file_id:
            continue
        suffix = Path(entry.name or "").suffix.casefold()
        if suffix != ".pal" and (entry.file_type or "").casefold() != "pal":
            continue
        data = _read_preview_mix_entry_bytes(
            archive,
            entry,
            max_bytes=64 * 1024,
            cancellation_event=cancellation_event,
        )
        if data is None:
            continue
        try:
            colors = decode_westwood_palette(data)
        except (UnicodeError, ValueError, struct.error):
            continue
        name = entry.name or QCoreApplication.translate(
            "EntryPreviewPane", "Unknown palette (0x{0:08X})"
        ).format(entry.file_id)
        palettes.append(
            PaletteOption(
                name,
                _pad_colors(colors),
                len(colors),
                QT_TRANSLATE_NOOP("EntryPreviewPane", "Current MIX"),
                "local",
            )
        )
        if len(palettes) >= 64:
            break
    return tuple(palettes)


def _load_sibling_palettes(
    path: Path,
    cancellation_event: _PaletteCancellationSignal = None,
) -> tuple[PaletteOption, ...]:
    palettes = []
    try:
        siblings = path.parent.iterdir()
        for candidate in siblings:
            _check_preview_cancellation(cancellation_event)
            if candidate.suffix.casefold() != ".pal" or candidate == path:
                continue
            try:
                if not candidate.is_file() or candidate.stat().st_size > 64 * 1024:
                    continue
                data = _read_preview_path_bytes(
                    candidate,
                    max_bytes=64 * 1024,
                    cancellation_event=cancellation_event,
                )
                if data is None:
                    continue
                colors = decode_westwood_palette(data)
            except (OSError, UnicodeError, ValueError, struct.error):
                continue
            palettes.append(
                PaletteOption(
                    candidate.name,
                    _pad_colors(colors),
                    len(colors),
                    QT_TRANSLATE_NOOP("EntryPreviewPane", "Same folder"),
                    "local",
                )
            )
            if len(palettes) >= 64:
                break
    except OSError:
        return ()
    return tuple(palettes)


def _load_palette_library(
    rules: tuple[PaletteLibraryRule, ...],
    cancellation_event: _PaletteCancellationSignal = None,
) -> tuple[PaletteOption, ...]:
    palettes = []
    for rule in rules:
        _check_preview_cancellation(cancellation_event)
        path = rule.path.expanduser()
        try:
            data = _read_preview_path_bytes(
                path,
                max_bytes=64 * 1024,
                cancellation_event=cancellation_event,
            )
            if data is None:
                continue
            colors = decode_westwood_palette(data)
        except (OSError, UnicodeError, ValueError, struct.error):
            continue
        palettes.append(
            PaletteOption(
                path.name,
                _pad_colors(colors),
                len(colors),
                QT_TRANSLATE_NOOP("EntryPreviewPane", "User library: {0}").format(path),
                "custom",
                rule.asset_pattern,
            )
        )
    return tuple(palettes)


# @arch mix-browser.preview-palette-selection utility | en: Selects automatic palette matches and groups the available sources | zh: 自动匹配色盘并按来源分组候选项
def _add_palette_sources(
    result: EntryPreviewResult,
    entry: MixEntry,
    *,
    archive: MixArchiveIndex | None = None,
    sibling_palettes: tuple[PaletteOption, ...] = (),
    palette_directory: Path | None = None,
    palette_theater: str = "auto",
    xcc_names_enabled: bool = True,
    community_names_enabled: bool = False,
    palette_library: tuple[PaletteLibraryRule, ...] = (),
    cancellation_event: Event | Callable[[], bool] | None = None,
    custom_palette_options: tuple[PaletteOption, ...] | None = None,
    game_palette_catalog: tuple[
        tuple[PaletteOption, ...], dict[str, dict[str, str]]
    ] | None = None,
    palette_context: tuple[str, ...] = (),
) -> EntryPreviewResult:
    _check_preview_cancellation(cancellation_event)
    custom_palettes = (
        custom_palette_options
        if custom_palette_options is not None
        else _load_palette_library(palette_library, cancellation_event)
    )
    palettes: list[PaletteOption] = list(custom_palettes)
    if archive is not None:
        palettes.extend(_load_archive_palettes(archive, entry, cancellation_event))
    palettes.extend(sibling_palettes)
    art_rules: dict[str, dict[str, str]] = {}
    if palette_directory is not None:
        if game_palette_catalog is None:
            game_palettes, art_rules = _load_game_palette_catalog(
                palette_directory,
                cancellation_event=cancellation_event,
            )
        else:
            game_palettes, art_rules = game_palette_catalog
        palettes.extend(game_palettes)
    gray = _grayscale_palette()
    palettes.append(gray)

    _check_preview_cancellation(cancellation_event)
    palette_use_categories = _palette_use_categories(art_rules)
    palettes = [
        replace(
            palette,
            use_categories=palette_use_categories.get(
                Path(palette.name).name.casefold(),
                (),
            ),
        )
        for palette in palettes
    ]

    _check_preview_cancellation(cancellation_event)
    unique: dict[tuple[object, ...], PaletteOption] = {}
    for palette in palettes:
        if palette.group == "custom":
            identity: tuple[object, ...] = (
                "custom",
                palette.name.casefold(),
                palette.colors,
                palette.source,
                palette.asset_pattern,
            )
        elif palette.group == "fallback":
            identity = ("fallback", palette.name.casefold(), palette.colors)
        else:
            identity = (palette.name.casefold(), palette.colors)
        unique.setdefault(identity, palette)
    selectable_palettes = [
        palette
        for palette in palettes
        if palette.group not in {"custom", "fallback"}
    ]
    matched_custom = next(
        (
            palette
            for palette in custom_palettes
            if _palette_rule_matches(palette.asset_pattern, entry.name or "")
        ),
        None,
    )
    rule_index = _get_game_art_rule_index(art_rules)
    preferred_names = _preferred_palette_names(
        entry.name or "",
        art_rules,
        palette_theater=palette_theater,
        asset_type=entry.file_type or Path(entry.name or "").suffix.lstrip("."),
        resolved_rules=_rules_for_asset(
            entry.name or "",
            art_rules,
            rule_index=rule_index,
        ),
        resolved_linked_names=rule_index.linked_palettes.get(
            Path(entry.name or "").stem.casefold(),
            (),
        ),
    )
    group_order = {name: index for index, (name, _) in enumerate(PALETTE_GROUPS)}
    group_order["other"] = group_order["game"]
    ordered = sorted(
        unique.values(),
        key=lambda palette: (
            group_order.get(palette.group, 3),
            palette.name.casefold() if palette.group == "local" else "",
            palette.source.casefold() if palette.group == "local" else "",
            palette.colors if palette.group == "local" else (),
        ),
    )

    game_rule_palette = None
    for preferred_name in preferred_names:
        for source_group in ("local", "game", "other"):
            game_rule_palette = next(
                (
                    palette
                    for palette in ordered
                    if palette.group == source_group
                    and _palette_basename_matches(palette.name, preferred_name)
                ),
                None,
            )
            if game_rule_palette is not None:
                break
        if game_rule_palette is not None:
            break

    contextual_names = _contextual_palette_names(
        entry.name or "",
        selectable_palettes,
        shp_dimensions=(
            result.frames[0].width,
            result.frames[0].height,
            len(result.frames),
        )
        if result.is_shp and result.frames
        else None,
        archive_palette_names=_archive_context_palette_names(
            palette_context,
            entry.file_type or Path(entry.name or "").suffix.lstrip("."),
            palette_theater,
            entry.name or "",
        ),
    )
    inferred_palette = None
    for source_group in ("local", "game", "other"):
        for contextual_name in contextual_names:
            inferred_palette = next(
                (
                    palette
                    for palette in ordered
                    if palette.group == source_group
                    and palette.name.casefold() == contextual_name.casefold()
                ),
                None,
            )
            if inferred_palette is not None:
                break
        if inferred_palette is not None:
            break

    stage_candidates = {
        "user_defined": matched_custom,
        "game_rules": game_rule_palette,
        "inference": inferred_palette,
        "fallback": gray,
    }
    default_palette = next(
        stage_candidates[stage.key]
        for stage in PALETTE_SELECTION_STAGES
        if stage_candidates[stage.key] is not None
    )
    default_palette_index = ordered.index(default_palette)
    if default_palette.group == "fallback":
        return replace(
            result,
            message=(
                QCoreApplication.translate(
                    "EntryPreviewPane",
                    "No matching palette could be identified; using grayscale. Choose a palette manually or set Palette Sources.",
                )
            ),
            palettes=tuple(ordered),
            default_palette_index=default_palette_index,
        )
    return replace(
        result,
        message=None,
        palettes=tuple(ordered),
        default_palette_index=default_palette_index,
    )


# @arch mix-browser.fallback-palette-classifier utility | en: Identifies SHP and VXL assets whose automatic palette resolves to grayscale | zh: 识别自动色盘最终回退为灰度色盘的 SHP 与 VXL 资源
class FallbackPaletteClassifier:
    def __init__(
        self,
        *,
        palette_directory: Path | None = None,
        palette_theater: str = "auto",
        xcc_names_enabled: bool = True,
        community_names_enabled: bool = False,
        palette_library: tuple[PaletteLibraryRule, ...] = (),
        cancellation_requested: Callable[[], bool] = lambda: False,
    ) -> None:
        self._palette_directory = palette_directory
        self._palette_theater = palette_theater
        self._xcc_names_enabled = xcc_names_enabled
        self._community_names_enabled = community_names_enabled
        self._palette_library = palette_library
        self._custom_palettes = _load_palette_library(palette_library)
        self._cancellation_requested = cancellation_requested
        self._game_palette_catalog: tuple[
            tuple[PaletteOption, ...], dict[str, dict[str, str]]
        ] | None = None
        self._game_palette_names: set[str] = set()
        self._game_palette_exact_stems: set[str] = set()
        self._game_palette_prefix_stems: tuple[str, ...] = ()
        self._game_palette_fuzzy_stems: tuple[str, ...] = ()
        self._game_art_rules: dict[str, dict[str, str]] = {}
        self._art_rule_reference_index: dict[str, tuple[dict[str, str], ...]] = {}
        self._art_rule_variant_index: dict[
            tuple[str, str], tuple[tuple[str, dict[str, str]], ...]
        ] = {}
        self._linked_cameo_stems: set[str] = set()
        self._linked_sidebar_palettes: dict[str, tuple[str, ...]] = {}
        self._unit_cameo_palette = "cameo.pal"
        self._game_indexes_ready = False
        self._archive_palettes: dict[
            tuple[str, int, int], tuple[PaletteOption, ...]
        ] = {}
        self._directory_palettes: dict[str, tuple[PaletteOption, ...]] = {}
        self._decision_cache: dict[tuple[str, ...], bool | None] = {}
        self._similarity_cache: dict[str, bool] = {}
        self._compiled_custom_patterns = tuple(
            compiled
            for palette in self._custom_palettes
            if palette.asset_pattern.strip()
            for compiled in (_compile_palette_pattern(palette.asset_pattern),)
            if compiled is not None
        )

    def uses_fallback(
        self,
        entry: MixEntry,
        *,
        archive: MixArchiveIndex | None = None,
        path: Path | None = None,
        palette_context: tuple[str, ...] = (),
    ) -> bool | None:
        asset_type = self._asset_type(entry)
        if asset_type not in {"shp", "shp-ts", "vxl"}:
            return None
        self._check_cancelled()

        if archive is not None:
            archive_key = (
                str(archive.path).casefold(),
                archive.source_offset,
                archive.source_size,
            )
            palette_sources = self._archive_palettes.get(archive_key)
            if palette_sources is None:
                palette_sources = _load_archive_palettes(archive, entry)
                self._archive_palettes[archive_key] = palette_sources
            source_kind = "archive"
            source_id = f"{archive_key[0]}:{archive_key[1]}:{archive_key[2]}"
        elif path is not None:
            directory_key = str(path.parent).casefold()
            palette_sources = self._directory_palettes.get(directory_key)
            if palette_sources is None:
                palette_sources = _load_sibling_palettes(path)
                self._directory_palettes[directory_key] = palette_sources
            source_kind = "directory"
            source_id = directory_key
        else:
            palette_sources = ()
            source_kind = "none"
            source_id = ""

        entry_name = entry.name or ""
        decision_key = (
            source_kind,
            source_id,
            entry_name.casefold(),
            entry.file_type or "",
            *(part.casefold() for part in palette_context),
        )
        if decision_key in self._decision_cache:
            return self._decision_cache[decision_key]

        # Any local palette prevents grayscale fallback; no preview palette list is needed.
        if palette_sources:
            self._decision_cache[decision_key] = False
            return False

        try:
            basename = Path(entry_name).name
            if any(pattern.search(basename) for pattern in self._compiled_custom_patterns):
                result = False
            else:
                self._ensure_game_palette_indexes()
                rules = self._rules_for_asset(entry_name)
                preferred_names = _preferred_palette_names(
                    entry_name,
                    self._game_art_rules,
                    palette_theater=self._palette_theater,
                    asset_type=entry.file_type or Path(entry_name).suffix.lstrip("."),
                    resolved_rules=rules,
                    resolved_linked_names=self._linked_palette_names(
                        Path(entry_name).stem.casefold()
                    ),
                )
                if any(
                    Path(name).name.casefold() in self._game_palette_names
                    for name in preferred_names
                ):
                    result = False
                elif any(
                    name.casefold() in self._game_palette_names
                    for name in _archive_context_palette_names(
                        palette_context,
                        asset_type,
                        self._palette_theater,
                        entry_name,
                    )
                ):
                    result = False
                else:
                    asset_stem = Path(entry_name).stem.casefold()
                    if asset_stem in self._game_palette_exact_stems or any(
                        asset_stem.startswith(palette_stem)
                        for palette_stem in self._game_palette_prefix_stems
                    ):
                        result = False
                    elif self._similar_game_palette_exists(asset_stem):
                        result = False
                    elif (
                        "cameo.pal" in self._game_palette_names
                        and _is_standard_cameo_shp(entry, archive=archive, path=path)
                    ):
                        result = False
                    else:
                        result = True
            self._decision_cache[decision_key] = result
            return result
        except CancelledError:
            raise
        except Exception:
            return None

    def _ensure_game_palette_indexes(self) -> None:
        if self._game_palette_catalog is None:
            if self._palette_directory is None:
                self._game_palette_catalog = ((), {})
            else:
                self._game_palette_catalog = _load_game_palette_catalog(
                    self._palette_directory,
                    cancellation_event=self._cancellation_requested,
                    scan_cancellation_event=self._cancellation_requested,
                )
        if self._game_indexes_ready:
            return

        palettes, self._game_art_rules = self._game_palette_catalog
        contextual_palettes = [
            palette
            for palette in palettes
            if palette.group in {"game", "other"}
        ]
        self._game_palette_names = {
            Path(palette.name).name.casefold() for palette in contextual_palettes
        }
        self._game_palette_exact_stems = {
            Path(palette.name).stem.casefold() for palette in contextual_palettes
        }
        self._game_palette_prefix_stems = tuple(
            sorted(
                {
                    Path(palette.name).stem.casefold()
                    for palette in contextual_palettes
                    if len(Path(palette.name).stem)
                    >= _MIN_PALETTE_PREFIX_STEM_LENGTH
                }
            )
        )
        self._game_palette_fuzzy_stems = tuple(
            sorted(
                {
                    Path(palette.name).stem.casefold()
                    for palette in palettes
                    if palette.group == "game"
                }
            )
        )

        references: dict[str, list[dict[str, str]]] = {}
        variants: dict[tuple[str, str], list[tuple[str, dict[str, str]]]] = {}
        for section, section_rules in self._game_art_rules.items():
            self._check_cancelled()
            reference_stems = tuple(
                dict.fromkeys(
                    stem
                    for stem in _palette_resource_stems(section_rules)
                )
            )
            for reference_stem in reference_stems:
                references.setdefault(reference_stem, []).append(section_rules)
            if not (
                _is_enabled(section_rules.get("newtheater", ""))
                or section_rules.get("_asset_kind") == "animation"
                or section_rules.get("foundation")
            ):
                continue
            for candidate_stem in dict.fromkeys((section, *reference_stems)):
                for signature in _new_theater_variant_signatures(candidate_stem):
                    variants.setdefault(signature, []).append(
                        (candidate_stem, section_rules)
                    )
        self._art_rule_reference_index = {
            stem: tuple(rules) for stem, rules in references.items()
        }
        self._art_rule_variant_index = {
            signature: tuple(candidates)
            for signature, candidates in variants.items()
        }

        self._unit_cameo_palette = self._game_art_rules.get("unitart", {}).get(
            "cameopalette",
            "cameo.pal",
        )
        linked_cameo_stems: set[str] = set()
        linked_sidebar_palettes: dict[str, list[str]] = {}
        for section_rules in self._game_art_rules.values():
            self._check_cancelled()
            for field in ("cameo", "altcameo"):
                cameo_stem = _resource_stem(section_rules.get(field, ""))
                if cameo_stem:
                    linked_cameo_stems.add(cameo_stem)
            sidebar_stem = _resource_stem(section_rules.get("sidebarimage", ""))
            if sidebar_stem:
                linked_sidebar_palettes.setdefault(sidebar_stem, []).append(
                    section_rules.get("sidebarpalette", "cameo.pal")
                )
        self._linked_cameo_stems = linked_cameo_stems
        self._linked_sidebar_palettes = {
            stem: tuple(palettes)
            for stem, palettes in linked_sidebar_palettes.items()
        }
        self._game_indexes_ready = True

    def _rules_for_asset(self, entry_name: str) -> dict[str, str]:
        stem = Path(entry_name).stem.casefold()
        rules = dict(self._game_art_rules.get(stem, {}))
        image_rules = list(self._art_rule_reference_index.get(stem, ()))
        for signature in _new_theater_variant_signatures(stem):
            image_rules.extend(
                section_rules
                for candidate_stem, section_rules in self._art_rule_variant_index.get(
                    signature,
                    (),
                )
                if _new_theater_variant_matches(candidate_stem, stem)
            )

        resolved_rule_kinds = {
            section_rules.get("_asset_kind")
            for section_rules in image_rules
            if section_rules.get("_asset_kind")
        }
        resolved_rule_kind = rules.get("_asset_kind")
        if resolved_rule_kind is None and len(resolved_rule_kinds) == 1:
            resolved_rule_kind = next(iter(resolved_rule_kinds))
        if resolved_rule_kind == "animation":
            family_stem = _animation_palette_family_stem(stem)
            if family_stem:
                image_rules.extend(
                    _animation_family_palette_rules(
                        family_stem,
                        self._game_art_rules,
                        self._art_rule_reference_index,
                        self._art_rule_variant_index,
                    )
                )

        unique_image_rules = []
        seen_rules: set[int] = set()
        for section_rules in image_rules:
            identity = id(section_rules)
            if identity not in seen_rules:
                seen_rules.add(identity)
                unique_image_rules.append(section_rules)
        fields = {field for section_rules in unique_image_rules for field in section_rules}
        for field in fields - rules.keys():
            values = {
                section_rules[field]
                for section_rules in unique_image_rules
                if field in section_rules
            }
            if len(values) == 1:
                rules[field] = next(iter(values))
        return rules

    def _linked_palette_names(self, entry_stem: str) -> tuple[str, ...]:
        linked: list[str] = []
        if entry_stem in self._linked_cameo_stems:
            linked.extend(_palette_value_names(self._unit_cameo_palette, "tem"))
        for sidebar_palette in self._linked_sidebar_palettes.get(entry_stem, ()):
            linked.extend(_palette_value_names(sidebar_palette, "tem"))
        return tuple(dict.fromkeys(linked))

    def _similar_game_palette_exists(self, asset_stem: str) -> bool:
        cache = self._similarity_cache
        if asset_stem in cache:
            return cache[asset_stem]
        for palette_stem in self._game_palette_fuzzy_stems:
            self._check_cancelled()
            if SequenceMatcher(
                None,
                asset_stem,
                palette_stem,
                autojunk=False,
            ).ratio() > _MIN_PALETTE_NAME_SIMILARITY:
                cache[asset_stem] = True
                return True
        cache[asset_stem] = False
        return False

    @staticmethod
    def _asset_type(entry: MixEntry) -> str:
        suffix_type = Path(entry.name or "").suffix.casefold().lstrip(".")
        if suffix_type in {"shp", "vxl"}:
            return suffix_type
        return (entry.file_type or "").casefold()

    def _check_cancelled(self) -> None:
        if self._cancellation_requested():
            raise CancelledError()


def _palette_rule_matches(pattern: str, entry_name: str) -> bool:
    if not pattern.strip():
        return False
    try:
        return re.search(pattern, Path(entry_name).name, re.IGNORECASE) is not None
    except re.error:
        return False


def _compile_palette_pattern(pattern: str) -> re.Pattern[str] | None:
    try:
        return re.compile(pattern, re.IGNORECASE)
    except re.error:
        return None


def _palette_basename_matches(palette_name: str, expected_name: str) -> bool:
    return Path(palette_name).name.casefold() == Path(expected_name).name.casefold()


def _check_palette_cancellation(
    cancellation_event: _PaletteCancellationSignal,
) -> None:
    _check_preview_cancellation(cancellation_event)


def _normalized_palette_directory(directory: Path) -> Path:
    try:
        return directory.expanduser().absolute()
    except OSError:
        return directory.expanduser()


# @arch mix-browser.palette-directory-cache-key utility | en: Normalizes a configured directory path for palette index lookup | zh: 规范化配置目录路径以查询色盘索引
def game_palette_catalog_directory_key(directory: Path) -> str:
    return os.path.normcase(str(_normalized_palette_directory(directory)))


def _palette_catalog_cache_path(directory_key: str) -> Path:
    digest = hashlib.sha256(directory_key.encode("utf-8")).hexdigest()
    return user_data_directory() / "cache" / "palette-catalog" / f"{digest}.json"


def _parse_persisted_palette_use_categories(
    value: object,
) -> dict[str, tuple[str, ...]] | None:
    if not isinstance(value, dict) or not value:
        return None

    categories_by_name: dict[str, set[str]] = {}
    for raw_name, raw_categories in value.items():
        if not isinstance(raw_name, str) or not isinstance(raw_categories, list):
            return None
        name = Path(raw_name).name.casefold()
        if not name or not raw_categories or any(
            not isinstance(category, str)
            or category not in _PALETTE_USE_CATEGORY_ORDER
            for category in raw_categories
        ):
            return None
        categories_by_name.setdefault(name, set()).update(raw_categories)

    return {
        name: tuple(
            category
            for category in _PALETTE_USE_CATEGORY_ORDER
            if category in categories
        )
        for name, categories in categories_by_name.items()
    }


def _parse_persisted_game_art_rule_index(
    value: object,
    art_rules: dict[str, dict[str, str]],
) -> _GameArtRuleIndex | None:
    if not isinstance(value, dict):
        return None
    raw_references = value.get("references")
    raw_variants = value.get("variants")
    raw_linked_palettes = value.get("linked_palettes")
    if (
        not isinstance(raw_references, dict)
        or not isinstance(raw_variants, list)
        or not isinstance(raw_linked_palettes, dict)
    ):
        return None

    references: dict[str, tuple[dict[str, str], ...]] = {}
    for stem, raw_sections in raw_references.items():
        if (
            not isinstance(stem, str)
            or not isinstance(raw_sections, list)
            or any(
                not isinstance(section, str) or section not in art_rules
                for section in raw_sections
            )
        ):
            return None
        references[stem] = tuple(art_rules[section] for section in raw_sections)

    variants: dict[
        tuple[str, str], tuple[tuple[str, dict[str, str]], ...]
    ] = {}
    for raw_variant in raw_variants:
        if (
            not isinstance(raw_variant, list)
            or len(raw_variant) != 3
            or not isinstance(raw_variant[0], str)
            or not isinstance(raw_variant[1], str)
            or not isinstance(raw_variant[2], list)
        ):
            return None
        signature = (raw_variant[0], raw_variant[1])
        if signature in variants:
            return None
        candidates = []
        for raw_candidate in raw_variant[2]:
            if (
                not isinstance(raw_candidate, list)
                or len(raw_candidate) != 2
                or not isinstance(raw_candidate[0], str)
                or not isinstance(raw_candidate[1], str)
                or raw_candidate[1] not in art_rules
            ):
                return None
            candidates.append((raw_candidate[0], art_rules[raw_candidate[1]]))
        variants[signature] = tuple(candidates)

    linked_palettes: dict[str, tuple[str, ...]] = {}
    for stem, raw_names in raw_linked_palettes.items():
        if (
            not isinstance(stem, str)
            or not isinstance(raw_names, list)
            or any(not isinstance(name, str) for name in raw_names)
        ):
            return None
        linked_palettes[stem] = tuple(raw_names)

    return _GameArtRuleIndex(references, variants, linked_palettes)


def _serialize_game_art_rule_index(
    index: _GameArtRuleIndex,
    art_rules: dict[str, dict[str, str]],
) -> dict[str, object] | None:
    section_by_rule_id = {
        id(section_rules): section
        for section, section_rules in art_rules.items()
    }

    def section_name(section_rules: dict[str, str]) -> str | None:
        return section_by_rule_id.get(id(section_rules))

    references: dict[str, list[str]] = {}
    for stem, section_rules in index.references.items():
        sections = [section_name(rules) for rules in section_rules]
        if any(section is None for section in sections):
            return None
        references[stem] = [section for section in sections if section is not None]

    variants = []
    for (prefix, suffix), candidates in index.variants.items():
        serialized_candidates = []
        for candidate_stem, section_rules in candidates:
            section = section_name(section_rules)
            if section is None:
                return None
            serialized_candidates.append([candidate_stem, section])
        variants.append([prefix, suffix, serialized_candidates])

    return {
        "references": references,
        "variants": variants,
        "linked_palettes": {
            stem: list(names)
            for stem, names in index.linked_palettes.items()
        },
    }


def _read_persisted_palette_catalog(
    directory_key: str,
) -> tuple[
    tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]],
    bool,
] | None:
    cache_path = _palette_catalog_cache_path(directory_key)
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        if (
            not isinstance(payload, dict)
            or payload.get("version") != _GAME_PALETTE_DISK_CACHE_VERSION
            or payload.get("directory") != directory_key
        ):
            return None
        raw_palettes = payload["palettes"]
        raw_rules = payload["art_rules"]
        if not isinstance(raw_palettes, list) or not isinstance(raw_rules, dict):
            return None
        palettes = []
        for item in raw_palettes:
            colors = tuple(
                tuple(int(channel) for channel in color)
                for color in item["colors"]
            )
            if any(
                len(color) != 3 or any(not 0 <= channel <= 255 for channel in color)
                for color in colors
            ):
                return None
            color_count = int(item["color_count"])
            if not 0 <= color_count <= 256 or len(colors) > 256:
                return None
            palettes.append(
                PaletteOption(
                    str(item["name"]),
                    colors,
                    color_count,
                    str(item.get("source", "")),
                    str(item.get("group", "other")),
                    str(item.get("asset_pattern", "")),
                )
            )
        rules = {
            str(section): {
                str(field): str(value)
                for field, value in fields.items()
            }
            for section, fields in raw_rules.items()
            if isinstance(fields, dict)
        }
        rule_index_cached = False
        use_categories_cached = False
        if (
            rules
            and payload.get("game_art_rule_index_version")
            == _GAME_ART_RULE_INDEX_DISK_CACHE_VERSION
        ):
            rule_index = _parse_persisted_game_art_rule_index(
                payload.get("game_art_rule_index"),
                rules,
            )
            if rule_index is not None:
                _cache_game_art_rule_index(rules, rule_index)
                rule_index_cached = True
        if (
            rules
            and payload.get("palette_use_categories_version")
            == _PALETTE_USE_CATEGORY_DISK_CACHE_VERSION
        ):
            use_categories = _parse_persisted_palette_use_categories(
                payload.get("palette_use_categories")
            )
            if use_categories is not None:
                _cache_palette_use_categories(rules, use_categories)
                use_categories_cached = True
        catalog = (tuple(palettes), rules)
        needs_update = bool(rules) and not (
            rule_index_cached and use_categories_cached
        )
        return catalog, needs_update
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _write_persisted_palette_catalog(
    directory_key: str,
    catalog: tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]],
    persisted_rule_index: dict[str, object] | None,
    use_categories: dict[str, tuple[str, ...]],
) -> None:
    cache_path = _palette_catalog_cache_path(directory_key)
    palettes, art_rules = catalog
    payload = {
        "version": _GAME_PALETTE_DISK_CACHE_VERSION,
        "directory": directory_key,
        "palettes": [
            {
                "name": palette.name,
                "colors": palette.colors,
                "color_count": palette.color_count,
                "source": palette.source,
                "group": palette.group,
                "asset_pattern": palette.asset_pattern,
            }
            for palette in palettes
        ],
        "art_rules": art_rules,
        "palette_use_categories_version": _PALETTE_USE_CATEGORY_DISK_CACHE_VERSION,
        "palette_use_categories": use_categories,
    }
    if persisted_rule_index is not None:
        payload["game_art_rule_index_version"] = (
            _GAME_ART_RULE_INDEX_DISK_CACHE_VERSION
        )
        payload["game_art_rule_index"] = persisted_rule_index
    temporary_path: Path | None = None
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=cache_path.parent,
            prefix=f"{cache_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(payload, temporary_file, separators=(",", ":"))
        os.replace(temporary_path, cache_path)
    except (OSError, TypeError, ValueError):
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def game_palette_catalog_is_ready_or_loading(directory: Path) -> bool:
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        generation = _GAME_PALETTE_GENERATIONS.get(directory_key, 0)
        cache_key = (directory_key, generation)
        return (
            cache_key in _GAME_PALETTE_CACHE
            or cache_key in _GAME_PALETTE_INFLIGHT
            or directory_key in _GAME_PALETTE_SCHEDULED
        )


def mark_game_palette_catalog_scheduled(directory: Path) -> None:
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        generation = _GAME_PALETTE_GENERATIONS.get(directory_key, 0)
        cache_key = (directory_key, generation)
        if (
            cache_key not in _GAME_PALETTE_CACHE
            and cache_key not in _GAME_PALETTE_INFLIGHT
        ):
            _GAME_PALETTE_SCHEDULED.add(directory_key)


def clear_game_palette_catalog_scheduled(directory: Path) -> None:
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        _GAME_PALETTE_SCHEDULED.discard(directory_key)


def invalidate_game_palette_catalog(directory: Path) -> None:
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        _GAME_PALETTE_GENERATIONS[directory_key] = (
            _GAME_PALETTE_GENERATIONS.get(directory_key, 0) + 1
        )
        for cache_key in tuple(_GAME_PALETTE_CACHE):
            if cache_key[0] == directory_key:
                del _GAME_PALETTE_CACHE[cache_key]


# @arch mix-browser.game-palette-catalog service | en: Reads palettes and art rules from the configured game directory | zh: 从配置的游戏目录读取色盘与美术规则
def _load_game_palette_catalog(
    directory: Path,
    *,
    cancellation_event: _PaletteCancellationSignal = None,
    scan_cancellation_event: _PaletteCancellationSignal = None,
    scan_started: Callable[[], None] | None = None,
    use_persisted_cache: bool = True,
) -> tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]]:
    _check_palette_cancellation(cancellation_event)
    normalized_directory = _normalized_palette_directory(directory)
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        _check_palette_cancellation(cancellation_event)
        generation = _GAME_PALETTE_GENERATIONS.get(directory_key, 0)
        cache_key = (directory_key, generation)
        cached = _GAME_PALETTE_CACHE.get(cache_key)
        if cached is not None:
            _get_game_art_rule_index(cached[1])
            return cached
        pending = _GAME_PALETTE_INFLIGHT.get(cache_key)
        owns_scan = pending is None
        if pending is None:
            pending = Future()
            _GAME_PALETTE_INFLIGHT[cache_key] = pending

    if owns_scan:
        try:
            persisted_catalog = (
                _read_persisted_palette_catalog(directory_key)
                if use_persisted_cache
                else None
            )
            if persisted_catalog is None:
                persisted_snapshot_needs_update = True
                # Palette discovery stays independent of the UI's name-source filters.
                if normalized_directory.is_dir():
                    if scan_started is not None:
                        scan_started()
                    result = _build_game_palette_catalog(
                        normalized_directory,
                        xcc_names_enabled=True,
                        community_names_enabled=True,
                        cancellation_event=scan_cancellation_event,
                    )
                else:
                    result = (), {}
            else:
                result, persisted_snapshot_needs_update = persisted_catalog
            _check_palette_cancellation(scan_cancellation_event)
            rule_index = _get_game_art_rule_index(result[1])
            use_categories = _palette_use_categories(result[1])
            persisted_rule_index = (
                _serialize_game_art_rule_index(rule_index, result[1])
                if persisted_snapshot_needs_update
                else None
            )
            _check_palette_cancellation(cancellation_event)
        except BaseException as exc:
            with _GAME_PALETTE_CACHE_LOCK:
                _GAME_PALETTE_INFLIGHT.pop(cache_key, None)
                pending.set_exception(exc)
            raise
        with _GAME_PALETTE_CACHE_LOCK:
            _GAME_PALETTE_INFLIGHT.pop(cache_key, None)
            if _GAME_PALETTE_GENERATIONS.get(directory_key, 0) == generation:
                _GAME_PALETTE_CACHE[cache_key] = result
                if persisted_snapshot_needs_update:
                    _write_persisted_palette_catalog(
                        directory_key,
                        result,
                        persisted_rule_index,
                        use_categories,
                    )
            pending.set_result(result)
        _check_palette_cancellation(cancellation_event)
        return result

    while True:
        _check_palette_cancellation(cancellation_event)
        try:
            return pending.result(timeout=0.1)
        except FutureTimeoutError:
            continue


# @arch mix-browser.game-palette-catalog-snapshot service | en: Loads or scans the reusable game palette snapshot | zh: 读取或扫描可复用的游戏色盘快照
def load_game_palette_catalog_snapshot(
    directory: Path,
    *,
    cancellation_event: Event | None = None,
    scan_started: Callable[[], None] | None = None,
) -> tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]]:
    try:
        return _load_game_palette_catalog(
            directory,
            cancellation_event=cancellation_event,
            scan_cancellation_event=cancellation_event,
            scan_started=scan_started,
        )
    finally:
        clear_game_palette_catalog_scheduled(directory)


# @arch mix-browser.refresh-game-palette-catalog service | en: Rebuilds and caches palette data for a game directory | zh: 重建并缓存游戏目录的色盘数据
def refresh_game_palette_catalog(
    directory: Path,
    *,
    cancellation_event: Event | None = None,
) -> tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]]:
    invalidate_game_palette_catalog(directory)
    return _load_game_palette_catalog(
        directory,
        cancellation_event=cancellation_event,
        scan_cancellation_event=cancellation_event,
        use_persisted_cache=False,
    )


def _build_game_palette_catalog(
    directory: Path,
    *,
    xcc_names_enabled: bool,
    community_names_enabled: bool,
    cancellation_event: _PaletteCancellationSignal = None,
) -> tuple[tuple[PaletteOption, ...], dict[str, dict[str, str]]]:
    palettes: list[PaletteOption] = []
    rule_configs: list[tuple[str, bytes]] = []
    seen_archives: set[tuple[str, int, int]] = set()
    pending = []

    for path in sorted(directory.glob("*.pal"), key=lambda item: item.name.casefold()):
        _check_palette_cancellation(cancellation_event)
        try:
            if path.stat().st_size > 64 * 1024:
                continue
            colors = decode_westwood_palette(path.read_bytes())
        except (OSError, UnicodeError, ValueError, struct.error):
            continue
        palettes.append(
            PaletteOption(
                path.name,
                _pad_colors(colors),
                len(colors),
                QT_TRANSLATE_NOOP("EntryPreviewPane", "Game folder"),
                "game",
            )
        )

    loader = MixArchiveLoader(
        xcc_names_enabled=xcc_names_enabled,
        community_names_enabled=community_names_enabled,
    )
    session = loader.create_session()
    root_archives = sorted(
        directory.glob("*.mix"),
        key=lambda item: (_game_mix_priority(item), item.name.casefold()),
    )
    for path in reversed(root_archives):
        _check_palette_cancellation(cancellation_event)
        try:
            pending.append((session.load(path), path.name, 0))
        except (OSError, ValueError):
            continue

    scanned_archives = 0
    while pending and scanned_archives < _MAX_GAME_PALETTE_ARCHIVES:
        _check_palette_cancellation(cancellation_event)
        archive, source_label, depth = pending.pop()
        archive_key = (
            str(archive.path).casefold(),
            archive.source_offset,
            archive.source_size,
        )
        if archive_key in seen_archives or depth > 8:
            continue
        seen_archives.add(archive_key)
        scanned_archives += 1

        for entry in archive.entries:
            _check_palette_cancellation(cancellation_event)
            name = entry.name or ""
            normalized_name = Path(name).name.casefold()
            if (
                normalized_name in _GAME_RULE_CONFIG_NAMES
                and len(rule_configs) < _MAX_GAME_RULE_CONFIGS
            ):
                data = _read_preview_mix_entry_bytes(
                    archive,
                    entry,
                    max_bytes=_MAX_GAME_RULE_CONFIG_BYTES,
                    cancellation_event=cancellation_event,
                )
                if data is not None:
                    rule_configs.append((normalized_name, data))

            is_palette = (
                Path(name).suffix.casefold() == ".pal"
                or (entry.file_type or "").casefold() == "pal"
            )
            if is_palette:
                data = _read_preview_mix_entry_bytes(
                    archive,
                    entry,
                    max_bytes=64 * 1024,
                    cancellation_event=cancellation_event,
                )
                if data is not None:
                    try:
                        colors = decode_westwood_palette(data)
                    except (UnicodeError, ValueError, struct.error):
                        pass
                    else:
                        palette_name = name or f"Unknown palette (0x{entry.file_id:08X})"
                        if len(palettes) < _MAX_GAME_PALETTES:
                            palettes.append(
                                PaletteOption(
                                    palette_name,
                                    _pad_colors(colors),
                                    len(colors),
                                    QT_TRANSLATE_NOOP("EntryPreviewPane", "Game: {0}").format(source_label),
                                    "game",
                                )
                            )

            is_mix = (
                Path(name).suffix.casefold() == ".mix"
                or (entry.file_type or "").casefold() == "mix"
            )
            if is_mix and depth < 8:
                try:
                    nested = session.load_nested(archive, entry)
                except (OSError, ValueError):
                    continue
                nested_name = name or f"0x{entry.file_id:08X}"
                pending.append((nested, f"{source_label}!{nested_name}", depth + 1))

    unique: dict[tuple[str, tuple[tuple[int, int, int], ...]], PaletteOption] = {}
    for palette in palettes:
        unique.setdefault((palette.name.casefold(), palette.colors), palette)
    return tuple(unique.values()), _read_game_art_palette_rules(directory, rule_configs)


def _read_game_art_palette_rules(
    directory: Path,
    archive_configs: list[tuple[str, bytes]],
) -> dict[str, dict[str, str]]:
    fields = (
        "palette",
        "custompalette",
        *_PALETTE_RESOURCE_REFERENCE_FIELDS,
        "newtheater",
        "terrainpalette",
        "altpalette",
        "animpalette",
        "cameo",
        "altcameo",
        "cameopalette",
        "sidebarimage",
        "sidebarpalette",
        "firerspalette",
        "foundation",
        "sequence",
        "rotates",
        "rotcount",
        "turretoffset",
        "barrellength",
        "voxel",
        "layer",
        "rate",
        "loopstart",
        "loopend",
        "loopcount",
        "start",
        "end",
    )
    rules: dict[str, dict[str, str]] = {}
    projectile_names: set[str] = set()
    particle_names: set[str] = set()
    particle_system_names: set[str] = set()

    def mark_resource_kind(value: str, kind: str) -> None:
        for stem in _palette_resource_stems(
            {"image": value}
        ):
            resource_rules = rules.setdefault(stem, {})
            previous = resource_rules.get("_asset_kind")
            if previous is None:
                resource_rules["_asset_kind"] = kind
            elif previous != kind:
                resource_rules["_asset_kind"] = "ambiguous"

    def merge_config(data: bytes) -> None:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")

        parser = configparser.ConfigParser(
            interpolation=None,
            strict=False,
            allow_no_value=True,
            delimiters=("=",),
            comment_prefixes=(";", "#", "//"),
            inline_comment_prefixes=(";",),
        )
        parser.optionxform = str.casefold
        try:
            parser.read_string(text)
        except configparser.Error:
            return

        for section in parser.sections():
            section_rules = rules.setdefault(section.casefold(), {})
            for field in fields:
                value = (parser.get(section, field, fallback="") or "").strip()
                if value:
                    section_rules[field] = value

            for field, value in parser.items(section):
                if not value:
                    continue
                if field == "projectile":
                    projectile_names.update(_palette_resource_stems({"image": value}))
                elif field in _ANIMATION_REFERENCE_FIELDS:
                    mark_resource_kind(value, "animation")

            if section.casefold() in {"overlaytypes", "terraintypes"}:
                for _, value in parser.items(section):
                    if value:
                        mark_resource_kind(value, "terrain")
            elif section.casefold() == "particles":
                particle_names.update(
                    stem
                    for _, value in parser.items(section)
                    if value
                    for stem in _palette_resource_stems({"image": value})
                )
            elif section.casefold() == "particlesystems":
                particle_system_names.update(
                    stem
                    for _, value in parser.items(section)
                    if value
                    for stem in _palette_resource_stems({"image": value})
                )
            elif section.casefold() == "voxelanims":
                for _, value in parser.items(section):
                    if value:
                        mark_resource_kind(value, "unit")

            if section.casefold() == "animations":
                for _, value in parser.items(section):
                    if not value:
                        continue
                    resource_name = value.split(";", 1)[0].split(",", 1)[0]
                    resource_stem = Path(resource_name.strip()).stem.casefold()
                    if resource_stem:
                        mark_resource_kind(resource_stem, "animation")
                in_animation_section = False
                for line in text.splitlines():
                    stripped = line.strip()
                    if not stripped or stripped.startswith((";", "#", "//")):
                        continue
                    if stripped.startswith("[") and "]" in stripped:
                        in_animation_section = (
                            stripped[1 : stripped.index("]")].strip().casefold()
                            == "animations"
                        )
                        continue
                    if not in_animation_section or "=" not in line:
                        continue
                    value = line.split("=", 1)[1].strip()
                    parts = value.split(";")
                    if (
                        len(parts) < 2
                        or not parts[0].strip().casefold().startswith("old_")
                    ):
                        continue
                    alias_stem = Path(parts[1].strip()).stem.casefold()
                    if alias_stem:
                        mark_resource_kind(alias_stem, "animation")

    configs_by_name: dict[str, list[bytes]] = {}
    for filename, data in archive_configs:
        configs_by_name.setdefault(filename, []).append(data)

    for filename in _GAME_RULE_CONFIG_NAMES:
        for data in configs_by_name.get(filename, ()):
            merge_config(data)
        path = directory / filename
        try:
            if path.stat().st_size > 8 * 1024 * 1024:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        merge_config(data)
    for projectile_name in projectile_names:
        projectile_rules = rules.get(projectile_name, {})
        image = projectile_rules.get("image", "")
        if not image:
            continue
        projectile_kind = (
            "unit" if _is_enabled(projectile_rules.get("firerspalette", "")) else "projectile"
        )
        mark_resource_kind(image, projectile_kind)
    for particle_name in particle_names | particle_system_names:
        particle_rules = rules.get(particle_name, {})
        image = particle_rules.get("image", "")
        if image:
            mark_resource_kind(image, "animation")
    for resource_stem, resource_rules in tuple(rules.items()):
        if resource_rules.get("_asset_kind") != "animation":
            continue
        # RA2/YR S and Y animation variants retain the base animation palette category.
        for faction_suffix in ("s", "y"):
            rules.setdefault(f"{resource_stem}{faction_suffix}", {"_asset_kind": "animation"})
    return rules


def _game_mix_priority(path: Path) -> int:
    name = path.name.casefold()
    if name in {"ra2.mix", "ra2md.mix", "expandmd01.mix"}:
        return 0
    if name.startswith(("movie", "movmd", "theme", "lang")):
        return 2
    return 1


def _preferred_palette_names(
    entry_name: str,
    art_rules: dict[str, dict[str, str]],
    *,
    palette_theater: str = "auto",
    asset_type: str = "",
    resolved_rules: dict[str, str] | None = None,
    resolved_linked_names: tuple[str, ...] | None = None,
) -> tuple[str, ...]:
    rules = (
        resolved_rules
        if resolved_rules is not None
        else _rules_for_asset(entry_name, art_rules)
    )
    theater = _theater_code(entry_name, palette_theater)
    stem = Path(entry_name).stem.casefold()
    if (
        _is_enabled(rules.get("newtheater", ""))
        or _is_building_buildup_shp(entry_name, asset_type)
    ) and len(stem) > 1:
        theater_letter = stem[1]
        if theater_letter not in _NEW_THEATER_PLACEHOLDER_LETTERS:
            theater = _THEATER_LETTER_TO_CODE.get(theater_letter, theater)
    custom_palette = rules.get("custompalette", "").strip().strip("\"'")
    if custom_palette.casefold() not in {"none", "default"}:
        custom_names = _custom_palette_names(custom_palette, theater)
        if custom_names:
            return custom_names

    configured_palette = rules.get("palette", "").strip().strip("\"'")
    if configured_palette.casefold() in {"none", "default"}:
        configured_palette = ""
    if configured_palette:
        return _palette_value_names(configured_palette, theater, expand_theater=True)
    elif _is_enabled(rules.get("altpalette", "")):
        return (_THEATER_SUFFIXES[theater][0],)
    elif _is_enabled(rules.get("newtheater", "")):
        return (_THEATER_SUFFIXES[theater][0],)
    elif _is_enabled(rules.get("animpalette", "")):
        return ("anim.pal",)
    elif _is_enabled(rules.get("terrainpalette", "")):
        return (_THEATER_SUFFIXES[theater][1],)
    elif "animpalette" in rules:
        return (_THEATER_SUFFIXES[theater][0],)

    linked_names = (
        resolved_linked_names
        if resolved_linked_names is not None
        else _linked_palette_names(entry_name, art_rules)
    )
    if linked_names:
        return linked_names

    if stem.endswith(("uico", "icon")):
        unit_art = art_rules.get("unitart", {})
        cameo_names = _palette_value_names(
            unit_art.get("cameopalette", "cameo.pal"),
            "tem",
        )
        if cameo_names:
            return cameo_names

    normalized_asset_type = (asset_type or Path(entry_name).suffix.lstrip(".")).casefold()
    if normalized_asset_type in {"shp", "shp-ts"}:
        if stem == "arrow":
            return ("mousepal.pal",)
        if re.fullmatch(r"ebtn-(?:dn|up)", stem):
            return ("sdbtnanm.pal",)
        if stem in {"pipbrd", "pips", "pips2"} or re.fullmatch(
            r"progbar(?:\d+|m)?",
            stem,
        ):
            return ("sidebar.pal",)
    asset_kind = _infer_asset_palette_kind(entry_name, rules, asset_type)
    if asset_kind == "animation":
        return ("anim.pal",)
    if asset_kind == "building":
        return (_THEATER_SUFFIXES[theater][0],)
    if asset_kind == "terrain":
        return (_THEATER_SUFFIXES[theater][1],)
    if asset_kind == "unit":
        return (_THEATER_SUFFIXES[theater][0],)

    return ()


def _rules_for_asset(
    entry_name: str,
    art_rules: dict[str, dict[str, str]],
    *,
    rule_index: _GameArtRuleIndex | None = None,
) -> dict[str, str]:
    stem = Path(entry_name).stem.casefold()
    rules = dict(art_rules.get(stem, {}))
    index = rule_index or _get_game_art_rule_index(art_rules)
    resource_rules = list(index.references.get(stem, ()))
    for signature in _new_theater_variant_signatures(stem):
        resource_rules.extend(
            section_rules
            for candidate_stem, section_rules in index.variants.get(signature, ())
            if _new_theater_variant_matches(candidate_stem, stem)
        )

    resolved_rule_kinds = {
        section_rules.get("_asset_kind")
        for section_rules in resource_rules
        if section_rules.get("_asset_kind")
    }
    resolved_rule_kind = rules.get("_asset_kind")
    if resolved_rule_kind is None and len(resolved_rule_kinds) == 1:
        resolved_rule_kind = next(iter(resolved_rule_kinds))

    if resolved_rule_kind == "animation":
        family_stem = _animation_palette_family_stem(stem)
        if family_stem:
            resource_rules.extend(
                _animation_family_palette_rules(
                    family_stem,
                    art_rules,
                    index.references,
                    index.variants,
                )
            )

    unique_rules = []
    seen_rules: set[int] = set()
    for section_rules in resource_rules:
        if id(section_rules) not in seen_rules:
            seen_rules.add(id(section_rules))
            unique_rules.append(section_rules)
    fields = {field for section_rules in unique_rules for field in section_rules}
    for field in fields - rules.keys():
        values = {
            section_rules[field]
            for section_rules in unique_rules
            if field in section_rules
        }
        if len(values) == 1:
            rules[field] = next(iter(values))
    return rules


def _animation_palette_family_stem(stem: str) -> str:
    prefix, separator, suffix = stem.rpartition("_")
    if separator and re.fullmatch(r"[a-z]", suffix):
        return prefix
    return ""


def _animation_family_palette_rules(
    family_stem: str,
    art_rules: dict[str, dict[str, str]],
    references: dict[str, tuple[dict[str, str], ...]],
    variants: dict[tuple[str, str], tuple[tuple[str, dict[str, str]], ...]],
) -> tuple[dict[str, str], ...]:
    family_rules = []
    direct_family_rules = art_rules.get(family_stem)
    if direct_family_rules is not None:
        family_rules.append(direct_family_rules)
    family_rules.extend(references.get(family_stem, ()))
    for signature in _new_theater_variant_signatures(family_stem):
        family_rules.extend(
            section_rules
            for candidate_stem, section_rules in variants.get(signature, ())
            if _new_theater_variant_matches(candidate_stem, family_stem)
        )

    matching_rules = []
    for section_rules in family_rules:
        has_explicit_palette = any(
            section_rules.get(field)
            for field in (
                "palette",
                "custompalette",
                "altpalette",
                "animpalette",
                "terrainpalette",
            )
        )
        family_kind = _infer_asset_palette_kind(family_stem, section_rules, "shp")
        if has_explicit_palette or family_kind in {"building", "terrain", "unit"}:
            matching_rules.append(section_rules)
    return tuple(matching_rules)


def _cache_game_art_rule_index(
    art_rules: dict[str, dict[str, str]],
    index: _GameArtRuleIndex,
) -> None:
    if not art_rules:
        return
    cache_key = id(art_rules)
    with _GAME_PALETTE_CACHE_LOCK:
        _GAME_ART_RULE_INDEX_CACHE[cache_key] = (art_rules, index)
        while len(_GAME_ART_RULE_INDEX_CACHE) > _MAX_GAME_ART_RULE_INDEX_CACHE:
            del _GAME_ART_RULE_INDEX_CACHE[next(iter(_GAME_ART_RULE_INDEX_CACHE))]


def _get_game_art_rule_index(
    art_rules: dict[str, dict[str, str]],
) -> _GameArtRuleIndex:
    if not art_rules:
        return _EMPTY_GAME_ART_RULE_INDEX

    cache_key = id(art_rules)
    with _GAME_PALETTE_CACHE_LOCK:
        cached = _GAME_ART_RULE_INDEX_CACHE.get(cache_key)
        if cached is not None and cached[0] is art_rules:
            return cached[1]

        references: dict[str, list[dict[str, str]]] = {}
        variants: dict[tuple[str, str], list[tuple[str, dict[str, str]]]] = {}
        linked_palettes: dict[str, list[str]] = {}
        unit_palette = art_rules.get("unitart", {}).get("cameopalette", "cameo.pal")
        for section, section_rules in art_rules.items():
            reference_stems = _palette_resource_stems(section_rules)
            for reference_stem in reference_stems:
                references.setdefault(reference_stem, []).append(section_rules)

            if (
                _is_enabled(section_rules.get("newtheater", ""))
                or section_rules.get("_asset_kind") == "animation"
                or section_rules.get("foundation")
            ):
                for candidate_stem in dict.fromkeys((section, *reference_stems)):
                    for signature in _new_theater_variant_signatures(candidate_stem):
                        variants.setdefault(signature, []).append(
                            (candidate_stem, section_rules)
                        )

            for field in ("cameo", "altcameo"):
                for candidate in section_rules.get(field, "").split(","):
                    linked_stem = _resource_stem(candidate)
                    if linked_stem:
                        linked_palettes.setdefault(linked_stem, []).extend(
                            _palette_value_names(unit_palette, "tem")
                        )
            sidebar_stem = _resource_stem(section_rules.get("sidebarimage", ""))
            if sidebar_stem:
                linked_palettes.setdefault(sidebar_stem, []).extend(
                    _palette_value_names(
                        section_rules.get("sidebarpalette", "cameo.pal"),
                        "tem",
                    )
                )

        index = _GameArtRuleIndex(
            references={key: tuple(value) for key, value in references.items()},
            variants={key: tuple(value) for key, value in variants.items()},
            linked_palettes={
                key: tuple(dict.fromkeys(value))
                for key, value in linked_palettes.items()
            },
        )
        _cache_game_art_rule_index(art_rules, index)
        return index


def _cache_palette_use_categories(
    art_rules: dict[str, dict[str, str]],
    categories: dict[str, tuple[str, ...]],
) -> None:
    if not art_rules:
        return
    cache_key = id(art_rules)
    with _GAME_PALETTE_CACHE_LOCK:
        _PALETTE_USE_CATEGORY_CACHE[cache_key] = (art_rules, categories)
        while len(_PALETTE_USE_CATEGORY_CACHE) > _MAX_GAME_ART_RULE_INDEX_CACHE:
            del _PALETTE_USE_CATEGORY_CACHE[next(iter(_PALETTE_USE_CATEGORY_CACHE))]


# @arch mix-browser.palette-use-categories utility | en: Infers palette uses from built-in rules and configured Art references | zh: 根据内置规则和已配置的 Art 引用推断色盘用途
def _palette_use_categories(
    art_rules: dict[str, dict[str, str]],
) -> dict[str, tuple[str, ...]]:
    category_order = {
        category: index
        for index, category in enumerate(_PALETTE_USE_CATEGORY_ORDER)
    }
    if not art_rules:
        return {
            name: tuple(sorted(categories, key=category_order.__getitem__))
            for name, categories in _DEFAULT_PALETTE_USE_CATEGORIES.items()
        }

    cache_key = id(art_rules)
    with _GAME_PALETTE_CACHE_LOCK:
        cached = _PALETTE_USE_CATEGORY_CACHE.get(cache_key)
        if cached is not None and cached[0] is art_rules:
            return cached[1]

    uses: dict[str, set[str]] = {
        name: set(categories)
        for name, categories in _DEFAULT_PALETTE_USE_CATEGORIES.items()
    }

    def add_palette_names(names: tuple[str, ...], categories: set[str]) -> None:
        for name in names:
            basename = Path(name).name.casefold()
            if basename:
                uses.setdefault(basename, set()).update(categories)

    rule_index = _get_game_art_rule_index(art_rules)
    unit_art = art_rules.get("unitart", {})
    add_palette_names(
        _palette_value_names(unit_art.get("cameopalette", "cameo.pal"), "tem"),
        {"interface"},
    )
    for palette_names in rule_index.linked_palettes.values():
        add_palette_names(palette_names, {"interface"})

    for asset_stem in art_rules:
        if asset_stem == "unitart":
            continue
        asset_name = f"{Path(asset_stem).stem}.shp"
        rules = _rules_for_asset(asset_name, art_rules, rule_index=rule_index)
        if not any(
            rules.get(field)
            for field in (
                "palette",
                "custompalette",
                "altpalette",
                "newtheater",
                "animpalette",
                "terrainpalette",
            )
        ):
            continue
        raw_kind = rules.get("_asset_kind")
        if raw_kind == "ambiguous":
            continue
        if raw_kind in {"animation", "terrain", "unit", "projectile"}:
            categories = {raw_kind}
        elif rules.get("foundation"):
            categories = {"building"}
        else:
            inferred_kind = _infer_asset_palette_kind(asset_name, rules, "shp")
            categories = (
                {inferred_kind}
                if inferred_kind in _PALETTE_USE_CATEGORY_ORDER
                else set()
            )
        if not categories:
            continue
        if _is_enabled(rules.get("firerspalette", "")):
            categories.add("projectile")

        for theater in _THEATER_SUFFIXES:
            palette_names = _preferred_palette_names(
                asset_name,
                art_rules,
                palette_theater=theater,
                asset_type="shp",
                resolved_rules=rules,
                resolved_linked_names=(),
            )
            add_palette_names(palette_names, categories)
            if _is_enabled(rules.get("terrainpalette", "")):
                add_palette_names(palette_names, {"terrain"})

    categorized = {
        name: tuple(sorted(categories, key=category_order.__getitem__))
        for name, categories in uses.items()
    }
    _cache_palette_use_categories(art_rules, categorized)
    return categorized


def _contextual_palette_names(
    entry_name: str,
    palettes: list[PaletteOption],
    *,
    archive_palette_names: tuple[str, ...] = (),
    shp_dimensions: tuple[int, int, int] | None = None,
) -> tuple[str, ...]:
    asset_stem = Path(entry_name).stem.casefold()
    local_palettes = [palette for palette in palettes if palette.group == "local"]
    game_palettes = [
        palette for palette in palettes if palette.group in {"game", "other"}
    ]

    local_exact_matches = tuple(
        dict.fromkeys(
            palette.name
            for palette in local_palettes
            if Path(palette.name).stem.casefold() == asset_stem
        )
    )
    if local_exact_matches:
        return local_exact_matches

    archive_family_palette_names = tuple(
        name
        for name in archive_palette_names
        if Path(name).stem.casefold().startswith(("mpls", "ldscrn"))
    )
    for archive_palette_name in archive_family_palette_names:
        for candidate_group in (local_palettes, game_palettes):
            archive_matches = tuple(
                dict.fromkeys(
                    palette.name
                    for palette in candidate_group
                    if _palette_basename_matches(palette.name, archive_palette_name)
                )
            )
            if archive_matches:
                return archive_matches

    game_exact_matches = tuple(
        dict.fromkeys(
            palette.name
            for palette in game_palettes
            if Path(palette.name).stem.casefold() == asset_stem
        )
    )
    if game_exact_matches:
        return game_exact_matches

    for archive_palette_name in archive_palette_names:
        archive_matches = tuple(
            dict.fromkeys(
                palette.name
                for candidate_group in (local_palettes, game_palettes)
                for palette in candidate_group
                if _palette_basename_matches(palette.name, archive_palette_name)
            )
        )
        if archive_matches:
            return archive_matches

    if shp_dimensions == (60, 48, 1):
        cameo_matches = tuple(
            dict.fromkeys(
                palette.name
                for candidate_group in (local_palettes, game_palettes)
                for palette in candidate_group
                if _palette_basename_matches(palette.name, "cameo.pal")
            )
        )
        if cameo_matches:
            return cameo_matches

    prefix_matches: dict[int, list[PaletteOption]] = {}
    for palette in local_palettes:
        palette_stem = Path(palette.name).stem.casefold()
        if (
            len(palette_stem) >= _MIN_PALETTE_PREFIX_STEM_LENGTH
            and asset_stem.startswith(palette_stem)
        ):
            prefix_matches.setdefault(len(palette_stem), []).append(palette)
    if prefix_matches:
        longest = max(prefix_matches)
        return tuple(
            dict.fromkeys(palette.name for palette in prefix_matches[longest])
        )

    prefix_matches = {}
    for palette in game_palettes:
        palette_stem = Path(palette.name).stem.casefold()
        if (
            len(palette_stem) >= _MIN_PALETTE_PREFIX_STEM_LENGTH
            and asset_stem.startswith(palette_stem)
        ):
            prefix_matches.setdefault(len(palette_stem), []).append(palette)
    if prefix_matches:
        longest = max(prefix_matches)
        return tuple(
            dict.fromkeys(palette.name for palette in prefix_matches[longest])
        )

    similar_local_palette = _best_similar_palette(asset_stem, local_palettes)
    if similar_local_palette is not None:
        return (similar_local_palette.name,)

    game_directory_palettes = [
        palette for palette in palettes if palette.group == "game"
    ]
    similar_game_palette = _best_similar_palette(
        asset_stem,
        game_directory_palettes,
    )
    if similar_game_palette is not None:
        return (similar_game_palette.name,)

    if local_palettes:
        selected_local = min(
            local_palettes,
            key=lambda palette: (
                palette.name.casefold(),
                palette.source.casefold(),
                palette.colors,
            ),
        )
        return (selected_local.name,)
    return ()


def _best_similar_palette(
    asset_stem: str,
    palettes: list[PaletteOption],
) -> PaletteOption | None:
    scored_palettes = [
        (
            SequenceMatcher(
                None,
                asset_stem,
                Path(palette.name).stem.casefold(),
                autojunk=False,
            ).ratio(),
            palette,
        )
        for palette in palettes
    ]
    if not scored_palettes:
        return None

    best_similarity = max(score for score, _ in scored_palettes)
    if best_similarity <= _MIN_PALETTE_NAME_SIMILARITY:
        return None

    return min(
        (
            palette
            for score, palette in scored_palettes
            if score == best_similarity
        ),
        key=lambda palette: (
            palette.name.casefold(),
            palette.source.casefold(),
            palette.colors,
        ),
    )


def _custom_palette_names(value: str, theater: str) -> tuple[str, ...]:
    normalized = value.strip().strip("\"'")
    if normalized.casefold() in {"", "none", "default"}:
        return ()
    if "~~~" in normalized:
        normalized = normalized.replace("~~~", theater)
    elif Path(normalized).suffix.casefold() != ".pal":
        normalized = f"{normalized}.pal"
    return (normalized.casefold(),)


def _palette_value_names(
    value: str,
    theater: str,
    *,
    expand_theater: bool = False,
) -> tuple[str, ...]:
    normalized = value.strip().strip("\"'")
    if normalized.casefold() in {"", "none", "default"}:
        return ()
    if Path(normalized).suffix.casefold() == ".pal":
        return (normalized.casefold(),)
    values = (
        [f"{normalized}{theater}.pal", f"{normalized}.pal"]
        if expand_theater
        else [f"{normalized}.pal"]
    )
    return tuple(value.casefold() for value in values)


def _linked_palette_names(
    entry_name: str,
    art_rules: dict[str, dict[str, str]],
) -> tuple[str, ...]:
    return _get_game_art_rule_index(art_rules).linked_palettes.get(
        Path(entry_name).stem.casefold(),
        (),
    )


def _references_resource(value: str, entry_stem: str) -> bool:
    return any(
        _resource_stem(candidate) == entry_stem
        for candidate in value.split(",")
    )


def _resource_stem(value: str) -> str:
    candidate = value.split(";", 1)[0].split(",", 1)[0]
    return Path(candidate.strip().strip("\"'")).stem.casefold()


def _palette_resource_stems(section_rules: dict[str, str]) -> tuple[str, ...]:
    stems = []
    for field in _PALETTE_RESOURCE_REFERENCE_FIELDS:
        for value in section_rules.get(field, "").split(","):
            stem = _resource_stem(value)
            if stem and stem not in {"default", "false", "none", "true", "yes"}:
                stems.append(stem)
    return tuple(dict.fromkeys(stems))


def _new_theater_variant_matches(value: str, entry_stem: str) -> bool:
    for value_part in value.split(","):
        candidate_stem = _resource_stem(value_part)
        candidate_stems = _new_theater_comparison_stems(candidate_stem)
        entry_stems = _new_theater_comparison_stems(entry_stem)

        for candidate_variant_stem in candidate_stems:
            for entry_variant_stem in entry_stems:
                if (
                    len(candidate_variant_stem) != len(entry_variant_stem)
                    or len(candidate_variant_stem) < 3
                ):
                    continue
                candidate_variant = candidate_variant_stem[1]
                entry_variant = entry_variant_stem[1]
                if (
                    candidate_variant_stem[0] == entry_variant_stem[0]
                    and candidate_variant != entry_variant
                    and (
                        candidate_variant in _THEATER_LETTER_TO_CODE
                        or candidate_variant in _NEW_THEATER_PLACEHOLDER_LETTERS
                    )
                    and (
                        entry_variant in _THEATER_LETTER_TO_CODE
                        or entry_variant in _NEW_THEATER_PLACEHOLDER_LETTERS
                    )
                    and candidate_variant_stem[2:] == entry_variant_stem[2:]
                ):
                    return True
    return False


def _new_theater_comparison_stems(stem: str) -> tuple[str, ...]:
    normalized = stem.replace("_", "")
    stems = [normalized]
    # Building buildup and damaged assets conventionally append MK and DM.
    for suffix in ("mk", "dm"):
        if normalized.endswith(suffix) and len(normalized) - len(suffix) >= 3:
            stems.append(normalized[: -len(suffix)])
    return tuple(dict.fromkeys(stems))


def _new_theater_variant_signatures(stem: str) -> tuple[tuple[str, str], ...]:
    stems = _new_theater_comparison_stems(stem)
    return tuple(
        dict.fromkeys(
            (candidate[0], candidate[2:])
            for candidate in stems
            if len(candidate) >= 3
        )
    )


def _infer_asset_palette_kind(
    entry_name: str,
    rules: dict[str, str],
    asset_type: str,
) -> str | None:
    normalized_asset_type = (
        asset_type or Path(entry_name).suffix.lstrip(".")
    ).casefold()
    if normalized_asset_type == "vxl":
        return "unit"

    stem = Path(entry_name).stem.casefold()
    if _is_enabled(rules.get("firerspalette", "")):
        return "unit"
    if _is_enabled(rules.get("newtheater", "")):
        return "unit"
    if _is_building_buildup_shp(entry_name, asset_type):
        return "unit"
    if stem.endswith("wall"):
        return "unit"
    configured_kind = rules.get("_asset_kind")
    if configured_kind == "animation":
        return "animation"
    if configured_kind == "terrain":
        return "terrain"
    if configured_kind in {"unit", "projectile"}:
        return "unit"
    if any(
        rules.get(field)
        for field in (
            "layer",
            "rate",
            "loopstart",
            "loopend",
            "loopcount",
            "start",
            "end",
        )
    ):
        return "animation"
    if rules.get("foundation"):
        return "building"
    if rules.get("cameo") or rules.get("altcameo"):
        return "unit"
    if any(
        rules.get(field)
        for field in ("sequence", "rotates", "rotcount", "turretoffset", "barrellength")
    ) or _is_enabled(rules.get("voxel", "")):
        return "unit"
    if Path(entry_name).suffix.casefold().lstrip(".") in _THEATER_SUFFIXES:
        return "terrain"
    if "smk" in stem or stem.endswith(("wake", "leak")) or stem.startswith("chrono"):
        return "animation"
    return None


def _theater_code(entry_name: str, configured_theater: str = "auto") -> str:
    suffix = Path(entry_name).suffix.casefold().lstrip(".")
    if suffix in _THEATER_SUFFIXES:
        return suffix
    configured = configured_theater.casefold()
    if configured in _THEATER_SUFFIXES:
        return configured
    return "tem"


def _is_building_buildup_shp(entry_name: str, asset_type: str) -> bool:
    suffix = Path(entry_name).suffix.casefold()
    normalized_type = asset_type.casefold()
    is_shp = suffix == ".shp" or normalized_type in {"shp", "shp-ts"}
    return is_shp and Path(entry_name).stem.casefold().endswith("mk")


def _is_standard_cameo_shp(
    entry: MixEntry,
    *,
    archive: MixArchiveIndex | None = None,
    path: Path | None = None,
) -> bool:
    if archive is not None:
        header = read_mix_entry_prefix(archive, entry, max_bytes=8)
    elif path is not None:
        try:
            with path.open("rb") as source:
                header = source.read(8)
        except OSError:
            return False
    else:
        return False
    if header is None or len(header) != 8:
        return False
    zero, width, height, frame_count = struct.unpack("<HHHH", header)
    return zero == 0 and (width, height, frame_count) == (60, 48, 1)


def _archive_context_palette_names(
    palette_context: tuple[str, ...],
    asset_type: str,
    palette_theater: str,
    entry_name: str = "",
) -> tuple[str, ...]:
    if asset_type.casefold() not in {"shp", "shp-ts"}:
        return ()
    has_generic_iso_archive = False
    for part in reversed(palette_context):
        archive_path = Path(part)
        if archive_path.suffix.casefold() != ".mix":
            continue
        archive_stem = archive_path.stem.casefold()
        if archive_stem == "cameo":
            return ("cameo.pal",)
        if archive_stem in {"load", "loadmd"}:
            loading_screen_palettes = _loading_screen_palette_names(entry_name)
            if loading_screen_palettes:
                return loading_screen_palettes
            continue
        if not archive_stem.startswith("iso"):
            theater = _THEATER_ARCHIVE_THEATERS.get(archive_stem)
            if theater is not None:
                return (_THEATER_SUFFIXES[theater][0],)
            continue
        theater_name = archive_stem[3:]
        if theater_name.endswith("md"):
            theater_name = theater_name[:-2]
        if theater_name == "gen":
            has_generic_iso_archive = True
            continue
        theater = _ISO_ARCHIVE_THEATERS.get(theater_name)
        if theater is not None:
            return (_THEATER_SUFFIXES[theater][1],)
    if has_generic_iso_archive:
        theater = _theater_code("", palette_theater)
        return (_THEATER_SUFFIXES[theater][1],)
    return ()


def _loading_screen_palette_names(entry_name: str) -> tuple[str, ...]:
    match = re.fullmatch(r"ls\d{3}([a-z]+?)(\d*)", Path(entry_name).stem.casefold())
    if match is None:
        return ()
    if not match.group(2):
        return (f"mpls{match.group(1)}.pal", "mpls.pal")
    palette_suffix = {"a": "a", "b": "a", "s": "s"}.get(match.group(1), "")
    return (f"ldscrn{palette_suffix}.pal",)


def _is_enabled(value: str) -> bool:
    return value.strip().casefold() in {"yes", "true", "1"}


def _rgb_triplets(data: bytes) -> tuple[tuple[int, int, int], ...]:
    return tuple(tuple(data[offset : offset + 3]) for offset in range(0, len(data) - 2, 3))


def _palette_with_fallback(
    colors: tuple[tuple[int, int, int], ...],
    name: str,
) -> PaletteOption:
    if not colors:
        colors = tuple((index, index, index) for index in range(256))
    return PaletteOption(name, _pad_colors(colors), len(colors))


def _pad_colors(colors: tuple[tuple[int, int, int], ...]) -> tuple[tuple[int, int, int], ...]:
    if len(colors) >= 256:
        return colors[:256]
    return (*colors, *((0, 0, 0),) * (256 - len(colors)))


def _grayscale_palette() -> PaletteOption:
    colors = tuple((value, value, value) for value in range(256))
    return PaletteOption("Grayscale", colors, 256, group="fallback")
