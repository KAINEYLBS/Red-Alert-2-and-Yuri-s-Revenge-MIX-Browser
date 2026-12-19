from __future__ import annotations

import configparser
import hashlib
import io
import json
import logging
import math
import os
import re
import struct
import tempfile
import wave
from array import array
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from concurrent.futures import (
    CancelledError,
    Future,
    TimeoutError as FutureTimeoutError,
)
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from threading import Event, RLock
from typing import BinaryIO

from PySide6.QtCore import (
    QByteArray,
    QBuffer,
    QCoreApplication,
    QIODevice,
    QT_TRANSLATE_NOOP,
)
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter

from mix_browser.features.archive.dat_format import DatRecord, parse_xcc_dat_contents
from mix_browser.features.archive.domain import (
    MixArchiveIndex,
    MixEntry,
    read_mix_entry_bytes,
    read_mix_entry_prefix,
)
from mix_browser.features.archive.loader import MixArchiveLoadSession, MixArchiveLoader
from mix_browser.features.archive.type_detection import detect_content_type
from mix_browser.shared.application_settings import user_data_directory
from mix_browser.features.browser.document_data import (
    DocumentPreviewResult,
    load_document_preview,
)
from mix_browser.features.browser.animation_timing import (
    AnimationTimingRules,
    parse_animation_timing_rules,
)
from mix_browser.features.browser.shp_sequences import (
    ShpFrameSegment,
    ShpFrameSegmentOpening,
    resolve_shp_frame_segments,
)
from mix_browser.features.browser.theater_variants import (
    NEW_THEATER_PLACEHOLDER_LETTERS as _NEW_THEATER_PLACEHOLDER_LETTERS,
    THEATER_LETTER_TO_CODE as _THEATER_LETTER_TO_CODE,
    new_theater_variant_matches as _new_theater_variant_matches,
    new_theater_variant_signatures as _new_theater_variant_signatures,
)
from mix_browser.features.browser.file_type_support import (
    IMAGE_PREVIEW_TYPES as _IMAGE_PREVIEW_TYPES,
    MAX_DAT_PREVIEW_BYTES as _MAX_DAT_PREVIEW_BYTES,
    MAX_IMAGE_PREVIEW_BYTES as _MAX_IMAGE_BYTES,
    MAX_IMAGE_PREVIEW_PIXELS as _MAX_IMAGE_PIXELS,
    MAX_MEDIA_PREVIEW_BYTES as _MAX_MEDIA_BYTES,
    is_previewable_file,
)


_LOGGER = logging.getLogger(__name__)
_MAX_SHP_FRAME_CACHE_BYTES = 32 * 1024 * 1024
_MAX_SHP_FRAME_CACHE_ENTRIES = 256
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
_MAX_GAME_RULE_CONFIG_BYTES = 4 * 1024 * 1024
_GAME_CONFIG_FILE_PAIRS = {
    "ra2": ("rules.ini", "art.ini"),
    "yr": ("rulesmd.ini", "artmd.ini"),
}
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
_UNIT_CONTEXT_ANIMATION_FIELDS = frozenset({"deployinganim"})
_MIN_PALETTE_PREFIX_STEM_LENGTH = 6
_MIN_PALETTE_FAMILY_PREFIX_LENGTH = 3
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


class _ShpDataSource:
    def __init__(
        self,
        *,
        size: int,
        data: bytes | None = None,
        path: Path | None = None,
        base_offset: int = 0,
    ) -> None:
        self.size = size
        self._data = data
        self._path = path
        self._base_offset = base_offset

    @classmethod
    def from_archive_entry(
        cls,
        archive: MixArchiveIndex,
        entry: MixEntry,
    ) -> _ShpDataSource:
        base_offset = archive.data_start + entry.offset
        source_end = archive.source_offset + archive.source_size
        if (
            entry.size <= 0
            or base_offset < archive.source_offset
            or base_offset + entry.size > source_end
        ):
            raise ValueError(
                QCoreApplication.translate(
                    "EntryPreviewPane",
                    "A SHP frame offset extends beyond the sprite data.",
                )
            )
        return cls(
            size=entry.size,
            path=archive.path,
            base_offset=base_offset,
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> _ShpDataSource:
        return cls(size=len(data), data=data)

    @contextmanager
    def open_at(self, offset: int) -> Iterator[BinaryIO]:
        if not 0 <= offset <= self.size:
            raise ValueError(
                QCoreApplication.translate(
                    "EntryPreviewPane",
                    "A SHP frame offset extends beyond the sprite data.",
                )
            )
        if self._data is not None:
            stream = io.BytesIO(self._data)
        elif self._path is not None:
            stream = self._path.open("rb")
        else:
            raise OSError("The SHP data source is unavailable.")
        try:
            stream.seek(self._base_offset + offset)
            yield stream
        finally:
            stream.close()

    def read_range(
        self,
        offset: int,
        size: int,
        cancellation_event: _PaletteCancellationSignal,
    ) -> bytes:
        if size < 0 or offset < 0 or offset + size > self.size:
            raise ValueError(
                QCoreApplication.translate(
                    "EntryPreviewPane",
                    "The SHP frame table is incomplete.",
                )
            )
        with self.open_at(offset) as stream:
            chunks = bytearray()
            remaining = size
            while remaining:
                _check_preview_cancellation(cancellation_event)
                chunk = stream.read(min(256 * 1024, remaining))
                if not chunk:
                    raise ValueError(
                        QCoreApplication.translate(
                            "EntryPreviewPane",
                            "The SHP frame table is incomplete.",
                        )
                    )
                chunks.extend(chunk)
                remaining -= len(chunk)
            _check_preview_cancellation(cancellation_event)
            return bytes(chunks)


@dataclass(frozen=True)
class _ShpFrameHeader:
    x: int
    y: int
    width: int
    height: int
    compression: int
    offset: int
    end: int
    is_empty: bool


# @arch mix-browser.shp-frame-sequence model | en: Decodes SHP frames on demand and keeps a bounded cache | zh: 按需解码 SHP 帧并维护有界缓存
class ShpFrameSequence(Sequence[IndexedFrame]):
    def __init__(
        self,
        source: _ShpDataSource,
        canvas_width: int,
        canvas_height: int,
        headers: tuple[_ShpFrameHeader, ...],
    ) -> None:
        self._source = source
        self._canvas_width = canvas_width
        self._canvas_height = canvas_height
        self._canvas_pixels = canvas_width * canvas_height
        self._headers = headers
        self._cache: OrderedDict[int, IndexedFrame] = OrderedDict()
        self._cache_bytes = 0
        self._cache_lock = RLock()

    def __len__(self) -> int:
        return len(self._headers)

    def is_empty_frame(self, index: int) -> bool:
        if index < 0:
            index += len(self._headers)
        if not 0 <= index < len(self._headers):
            raise IndexError("SHP frame index out of range.")
        header = self._headers[index]
        return header.is_empty or header.width == 0 or header.height == 0

    def __getitem__(
        self,
        index: int | slice,
    ) -> IndexedFrame | tuple[IndexedFrame, ...]:
        if isinstance(index, slice):
            return tuple(self[item] for item in range(*index.indices(len(self))))
        if not isinstance(index, int):
            raise TypeError("SHP frame indices must be integers or slices.")
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError("SHP frame index out of range.")
        return self.get_frame(index)

    def __iter__(self) -> Iterator[IndexedFrame]:
        for index in range(len(self)):
            yield self[index]

    def get_frame(
        self,
        index: int,
        cancellation_event: _PaletteCancellationSignal = None,
    ) -> IndexedFrame:
        if index < 0:
            index += len(self)
        if not 0 <= index < len(self):
            raise IndexError("SHP frame index out of range.")
        _check_preview_cancellation(cancellation_event)
        with self._cache_lock:
            cached = self._cache.get(index)
            if cached is not None:
                self._cache.move_to_end(index)
                return cached
            frame = self._decode_frame(index, cancellation_event)
            frame_bytes = len(frame.pixels)
            if frame_bytes <= _MAX_SHP_FRAME_CACHE_BYTES:
                self._cache[index] = frame
                self._cache_bytes += frame_bytes
                while (
                    self._cache_bytes > _MAX_SHP_FRAME_CACHE_BYTES
                    or len(self._cache) > _MAX_SHP_FRAME_CACHE_ENTRIES
                ):
                    _old_index, old_frame = self._cache.popitem(last=False)
                    self._cache_bytes -= len(old_frame.pixels)
            return frame

    def _decode_frame(
        self,
        index: int,
        cancellation_event: _PaletteCancellationSignal,
    ) -> IndexedFrame:
        header = self._headers[index]
        if header.is_empty or header.width == 0 or header.height == 0:
            return IndexedFrame(
                self._canvas_width,
                self._canvas_height,
                bytes(self._canvas_pixels),
                is_empty=True,
            )

        canvas = bytearray(self._canvas_pixels)
        copy_width = max(0, min(header.width, self._canvas_width - header.x))
        copy_height = max(0, min(header.height, self._canvas_height - header.y))
        frame_range_size = header.end - header.offset
        consumed = 0

        with self._source.open_at(header.offset) as stream:

            def read_exact(size: int, message: str) -> bytes:
                nonlocal consumed
                if size < 0 or consumed + size > frame_range_size:
                    raise ValueError(
                        QCoreApplication.translate("EntryPreviewPane", message)
                    )
                data = bytearray()
                remaining = size
                while remaining:
                    _check_preview_cancellation(cancellation_event)
                    chunk = stream.read(min(256 * 1024, remaining))
                    if not chunk:
                        raise ValueError(
                            QCoreApplication.translate("EntryPreviewPane", message)
                        )
                    data.extend(chunk)
                    remaining -= len(chunk)
                consumed += size
                return bytes(data)

            for row in range(header.height):
                if row & 0x1F == 0:
                    _check_preview_cancellation(cancellation_event)
                if header.compression in {0, 1}:
                    row_pixels = read_exact(
                        header.width,
                        QT_TRANSLATE_NOOP(
                            "EntryPreviewPane",
                            "An uncompressed SHP frame is incomplete.",
                        ),
                    )
                else:
                    scanline_header = read_exact(
                        2,
                        QT_TRANSLATE_NOOP(
                            "EntryPreviewPane",
                            "A compressed SHP scanline header is incomplete.",
                        ),
                    )
                    scanline_size = struct.unpack("<H", scanline_header)[0]
                    encoded_size = scanline_size - 2
                    encoded = read_exact(
                        encoded_size,
                        QT_TRANSLATE_NOOP(
                            "EntryPreviewPane",
                            "A compressed SHP scanline exceeds its frame range.",
                        ),
                    )
                    if header.compression == 2:
                        if len(encoded) != header.width:
                            raise ValueError(
                                QCoreApplication.translate(
                                    "EntryPreviewPane",
                                    "A compressed SHP scanline has an unexpected width.",
                                )
                            )
                        row_pixels = encoded
                    else:
                        decoded_row = bytearray(header.width)
                        output = 0
                        source_index = 0
                        while (
                            source_index < len(encoded)
                            and output < header.width
                        ):
                            value = encoded[source_index]
                            source_index += 1
                            if value == 0:
                                if source_index >= len(encoded):
                                    raise ValueError(
                                        QCoreApplication.translate(
                                            "EntryPreviewPane",
                                            "A SHP zero-run is incomplete.",
                                        )
                                    )
                                count = encoded[source_index]
                                source_index += 1
                                run_length = count or 1
                                output += min(run_length, header.width - output)
                            else:
                                decoded_row[output] = value
                                output += 1
                        if output != header.width:
                            raise ValueError(
                                QCoreApplication.translate(
                                    "EntryPreviewPane",
                                    "A compressed SHP scanline does not fill its frame width.",
                                )
                            )
                        row_pixels = decoded_row

                if row < copy_height and copy_width:
                    target_start = (
                        (header.y + row) * self._canvas_width + header.x
                    )
                    canvas[
                        target_start : target_start + copy_width
                    ] = row_pixels[:copy_width]

        _check_preview_cancellation(cancellation_event)
        return IndexedFrame(
            self._canvas_width,
            self._canvas_height,
            bytes(canvas),
        )


# @arch mix-browser.recognize-shp-shadow-layout utility | en: Recognizes a per-file SHP shadow half from its indexed mask pixels | zh: 根据索引遮罩像素识别单个 SHP 的阴影半区
def _shp_has_recognized_paired_shadow_layout(
    frames: Sequence[IndexedFrame],
    cancellation_event: _PaletteCancellationSignal = None,
) -> bool:
    frame_count = len(frames)
    if frame_count < 2 or frame_count % 2:
        return False
    half = frame_count // 2
    shadow_frame_count = 0
    for shadow_index in range(half, frame_count):
        _check_preview_cancellation(cancellation_event)
        shadow = (
            frames.get_frame(shadow_index, cancellation_event)
            if isinstance(frames, ShpFrameSequence)
            else frames[shadow_index]
        )
        pixels = shadow.pixels
        if shadow.is_empty or not any(pixels):
            continue
        if max(pixels, default=0) > 1:
            return False
        shadow_frame_count += 1

    # A shadow frame's partner is determined by its position in the paired
    # halves. The paired image's palette indices say nothing about whether the
    # second-half frame is a shadow, so do not use image color content here.
    return shadow_frame_count > 0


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
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Read one matching Rules/Art pair: rules.ini and art.ini for RA2, or rulesmd.ini and artmd.ini for YR."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Keep Rules and Art separate. Match the exact-case Rules key Image to the exact-case Art section named by its value; if Image is absent, match the exact-case section names."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Loose game-root files take priority. MIX sources are checked in this order: numbered expansion archives, the matching main archive, then its direct local/localmd child. Higher expansion numbers take priority."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "YR 1.000 uses expand##.mix when no expandmd##.mix exists. Other nested MIX archives are not searched for Rules/Art files."),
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
    ),
    PaletteSelectionStage(
        "inference",
        QT_TRANSLATE_NOOP("EntryPreviewPane", "Inference"),
        (
            QT_TRANSLATE_NOOP("EntryPreviewPane", "First compare asset and palette basename stems for exact equality, case-insensitively, with no minimum-length requirement. Check current-MIX/same-folder palettes before game-folder palettes."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "A SHP in cameo.mix uses cameo.pal when available."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Numbered loading-screen SHPs use ldscrna.pal for the A and B families, ldscrns.pal for the S family, and ldscrn.pal for other letter families. Named SHPs in RA2 load.mix use mpls.pal, except Observer uses mplsobs.pal. In YR loadmd.mix, named SHPs use mpls plus the first letter of the name (for example, Cuba uses mplsc.pal); United Kingdom uses mplsuk.pal, Observer uses mplsobs.pal, and Yuri uses mpyls.pal. A matching family palette is preferred over the generic mpls.pal fallback. Exact matches in the current MIX or same folder take precedence."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "After exact basename and archive-context matches, a one-frame SHP with a 60 by 48 canvas is treated as a cameo and uses cameo.pal when available; this precedes prefix and family matching."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "For SHPs in ISO MIX archives, parse iso<theater> or iso<theater>md and use that theater's ISO palette; temp and snow are aliases for tem and sno. isogen and isogenmd use the configured theater; Auto uses tem. This follows exact basename matching and precedes prefix and family matching."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "For SHP assets in a named non-ISO theater MIX, infer the theater from the nearest matching archive name and use its unit palette. Recognized names include temperat, snow/snowmd, urban, desert/des, lunar/lun, and urbann/ubn. This follows exact basename matching and precedes prefix and family matching."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "Built-in SHP UI families use their matching game palettes: arrow uses mousepal.pal; ebtn-dn/up use sdbtnanm.pal; pipbrd, pips/pips2, and progbar/progbar2/progbarm use sidebar.pal."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If there is no exact stem match, compare filename prefixes. A palette stem must contain at least {0} characters and prefix-match the asset stem; the longest match wins. Check current-MIX/same-folder palettes before game-folder palettes."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If no exact or prefix match applies, compare case-folded asset and current-MIX/same-folder palette stems. A family match requires at least {0} shared leading characters; prefer the longest shared prefix. Break ties by case-insensitive palette name, source, then color values."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If no local family match applies, compare game-directory palette stems using the same shared-prefix rule and minimum length of {0}. Break ties by case-insensitive palette name, source, then color values."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If neither local nor game-directory family matching applies, choose one local palette deterministically by case-insensitive palette name, source, then color values. Do not choose an unrelated game-directory palette at this step."),
            QT_TRANSLATE_NOOP("EntryPreviewPane", "If inference finds no palette and no local palette is available, use grayscale."),
        ),
        detail_format_arguments=(
            (7, (_MIN_PALETTE_PREFIX_STEM_LENGTH,)),
            (8, (_MIN_PALETTE_FAMILY_PREFIX_LENGTH,)),
            (9, (_MIN_PALETTE_FAMILY_PREFIX_LENGTH,)),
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
    ("loading", QT_TRANSLATE_NOOP("EntryPreviewPane", "Loading Screens")),
    ("interface", QT_TRANSLATE_NOOP("EntryPreviewPane", "Interface and Cameos")),
    ("other", QT_TRANSLATE_NOOP("EntryPreviewPane", "Other or Unclassified")),
)


# @arch mix-browser.palette-library-rule model | en: Stores a user palette and the asset-name pattern that selects it | zh: 保存用户色盘及用于匹配资源名的规则
@dataclass(frozen=True)
class PaletteLibraryRule:
    path: Path
    asset_pattern: str = ""


# @arch mix-browser.game-config-file model | en: Holds a selected game configuration file and its resolved source path | zh: 保存选中的游戏配置文件及其实际来源路径
@dataclass(frozen=True)
class _GameConfigFile:
    data: bytes
    source: str


# @arch mix-browser.game-config-text-decoder utility | en: Decodes cached Rules and Art bytes using the supported game configuration encodings | zh: 使用支持的游戏配置编码解码缓存的 Rules 与 Art 字节
def _decode_game_config_text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# @arch mix-browser.game-config-conflict model | en: Identifies a repeated Rules or Art entry that prevents reliable timing lookup | zh: 标识导致时序规则无法可靠读取的重复 Rules 或 Art 项
@dataclass(frozen=True)
class GameConfigConflict:
    config_kind: str
    conflict_kind: str
    section: str
    key: str = ""


# @arch mix-browser.game-config-variant model | en: Holds one version's parsed Art rules, source files, configuration snapshots, timing conflicts, and SHP frame segments | zh: 保存单个版本解析后的 Art 规则、来源文件与配置快照、时序冲突及 SHP 帧分段
@dataclass(frozen=True)
class GameConfigVariant:
    art_rules: dict[str, dict[str, str]]
    rules_source: str = ""
    art_source: str = ""
    timing_conflicts: dict[str, tuple[GameConfigConflict, ...]] | None = None
    shp_segments: dict[str, tuple[ShpFrameSegment, ...]] | None = None
    rules_text: str = ""
    art_text: str = ""


# @arch mix-browser.game-palette-catalog model | en: Holds game palettes and independent RA2/YR configuration variants | zh: 保存游戏色盘以及彼此独立的 RA2/YR 配置版本
@dataclass(frozen=True)
class GamePaletteCatalog:
    palettes: tuple[PaletteOption, ...]
    variants: dict[str, GameConfigVariant]

    @property
    def available_variants(self) -> tuple[str, ...]:
        return tuple(variant for variant in ("ra2", "yr") if variant in self.variants)

    @property
    def default_variant(self) -> str:
        if "yr" in self.variants:
            return "yr"
        if "ra2" in self.variants:
            return "ra2"
        return "yr"

    def resolve_variant(self, requested: str) -> str:
        if requested in self.variants:
            return requested
        return self.default_variant

    def config_for(self, variant: str) -> GameConfigVariant:
        resolved = self.resolve_variant(variant)
        return self.variants.get(resolved, GameConfigVariant({}))


# @arch mix-browser.game-palette-catalog-input-fingerprint utility | en: Fingerprints target files used by the palette catalog's existing invalidation policy | zh: 按色盘目录原有失效策略为目标文件生成指纹
def _game_palette_catalog_target_fingerprint(directory: Path) -> str | None:
    relevant_config_names = {
        "art.ini",
        "artmd.ini",
        "rules.ini",
        "rulesmd.ini",
    }
    records: list[tuple[str, str, int, int, int, int, int]] = []
    try:
        for path in directory.iterdir():
            if not path.is_file():
                continue
            folded_name = path.name.casefold()
            if path.suffix.casefold() not in {".mix", ".pal"} and (
                folded_name not in relevant_config_names
            ):
                continue
            info = path.stat()
            records.append(
                (
                    folded_name,
                    path.name,
                    info.st_size,
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                    info.st_dev,
                    info.st_ino,
                )
            )
    except OSError:
        return None
    digest = hashlib.sha256()
    for record in sorted(records):
        digest.update(json.dumps(record, separators=(",", ":")).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


# @arch mix-browser.game-palette-catalog-algorithm-fingerprint utility | en: Fingerprints normalized palette catalog algorithm inputs | zh: 为规范化色盘目录算法输入生成指纹
def _game_palette_catalog_algorithm_fingerprint() -> str:
    fingerprint_inputs = {
        "algorithm": {
            "version": _GAME_PALETTE_CATALOG_FINGERPRINT_ALGORITHM_VERSION,
            "config_file_pairs": sorted(_GAME_CONFIG_FILE_PAIRS.items()),
            "palette_reference_fields": _PALETTE_RESOURCE_REFERENCE_FIELDS,
            "animation_reference_fields": _ANIMATION_REFERENCE_FIELDS,
            "unit_context_animation_fields": sorted(_UNIT_CONTEXT_ANIMATION_FIELDS),
            "theater_suffixes": sorted(
                (key, value) for key, value in _THEATER_SUFFIXES.items()
            ),
            "max_archives": _MAX_GAME_PALETTE_ARCHIVES,
            "max_nested_mix_depth": 8,
            "max_palettes": _MAX_GAME_PALETTES,
            "max_palette_bytes": 64 * 1024,
            "max_rule_config_bytes": _MAX_GAME_RULE_CONFIG_BYTES,
        },
    }
    canonical = json.dumps(
        fingerprint_inputs,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


_GAME_PALETTE_CACHE: dict[
    tuple[str, int, str],
    GamePaletteCatalog,
] = {}
_GAME_PALETTE_INFLIGHT: dict[
    tuple[str, int, str],
    Future[GamePaletteCatalog],
] = {}
_GAME_PALETTE_GENERATIONS: dict[str, int] = {}
_GAME_PALETTE_SCHEDULED: set[str] = set()
_GAME_PALETTE_CACHE_LOCK = RLock()
_GAME_PALETTE_DISK_CACHE_VERSION = 37
_GAME_PALETTE_CATALOG_FINGERPRINT_ALGORITHM_VERSION = 5
_GAME_PALETTE_STALE_CACHE_ALLOWED: set[str] = set()
_GAME_ART_RULE_INDEX_DISK_CACHE_VERSION = 1
_PALETTE_USE_CATEGORY_DISK_CACHE_VERSION = 2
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
    "loading",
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

# These named palettes are used by game screens outside the Art resource graph.
_DEFAULT_PALETTE_USE_CATEGORIES.update(
    {
        name: frozenset({"interface"})
        for name in (
            "alogo.pal",
            "ascore.pal",
            "autologinquery.pal",
            "buddylist.pal",
            "dialog.pal",
            "dialogn.pal",
            "dialogy.pal",
            "fsalg.pal",
            "fsbkgdlg.pal",
            "fsscrn.pal",
            "fsslg.pal",
            "fullfnt3.pal",
            "gditarget.pal",
            "gls.pal",
            "glsmd.pal",
            "grfxtxt.pal",
            "loginscreen.pal",
            "mainbttn.pal",
            "mnscrnlcoopgamesetup.pal",
            "mnscrnlcustomizebattle.pal",
            "mnscrnlcustommatchlobby.pal",
            "mnscrnlmyinformation.pal",
            "mpascrn.pal",
            "mpsscrn.pal",
            "mpyls.pal",
            "mpyscrn.pal",
            "multiplayselection.pal",
            "newnick2.pal",
            "nodtarget.pal",
            "quickmatch.pal",
            "radar.pal",
            "radaryuri.pal",
            "registrationscreen.pal",
            "rlogo.pal",
            "shell.pal",
            "shell2.pal",
            "sidefnt3.pal",
            "sscore.pal",
            "sycrtmd.pal",
            "uibkgd.pal",
            "uibkgdy.pal",
            "wdt.pal",
            "wdttrgt.pal",
            "woloptions.pal",
            "wolsoundoptions.pal",
            "yrii.pal",
            "yscore.pal",
            "yscrbkl.pal",
            "yscrbksm.pal",
        )
    }
)
_DEFAULT_PALETTE_USE_CATEGORIES.update(
    {
        name: frozenset({"loading"})
        for name in (
            "ldscrn.pal",
            "ldscrna.pal",
            "ldscrns.pal",
            "ls800a01.pal",
            "ls800a02.pal",
            "ls800a03.pal",
            "ls800a04.pal",
            "ls800a05.pal",
            "ls800a06.pal",
            "ls800a07.pal",
            "ls800ca.pal",
            "ls800cs.pal",
            "ls800cwa.pal",
            "ls800cy.pal",
            "ls800s01.pal",
            "ls800s02.pal",
            "ls800s03.pal",
            "ls800s04.pal",
            "ls800s05.pal",
            "ls800s06.pal",
            "ls800s07.pal",
            "mpls.pal",
            "mplsc.pal",
            "mplsf.pal",
            "mplsg.pal",
            "mplsi.pal",
            "mplsk.pal",
            "mplsl.pal",
            "mplsobs.pal",
            "mplsr.pal",
            "mplsu.pal",
            "mplsuk.pal",
            "spldbr.pal",
        )
    }
)
_DEFAULT_PALETTE_USE_CATEGORIES.update(
    {
        name: frozenset({"building"})
        for name in (
            "libdes.pal",
            "liblun.pal",
            "libtem.pal",
            "libubn.pal",
            "liburb.pal",
        )
    }
)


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
    frames: Sequence[IndexedFrame] = ()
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
    animation_timing: AnimationTimingRules | None = None
    animation_timing_context: str = ""
    animation_game_version: str = "yr"
    available_game_versions: tuple[str, ...] = ()
    animation_config_sources: tuple[tuple[str, str], ...] = ()
    animation_config_contents: tuple[tuple[str, str], ...] = ()
    animation_config_conflicts: tuple[GameConfigConflict, ...] = ()
    animation_config_from_index: bool = False
    shp_frame_segments: tuple[ShpFrameSegment, ...] = ()
    has_recognized_shp_shadow_layout: bool = False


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
    game_config_version: str = "yr",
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
    asset_type = file_type or suffix[1:]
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
            game_config_version=game_config_version,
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
    if asset_type.upper() in _IMAGE_PREVIEW_TYPES:
        return _load_common_image_preview(
            archive,
            entry,
            asset_type,
            cancellation_event,
        )
    if asset_type in {"vxl", "hva"}:
        result = _load_vxl_preview(
            archive,
            entry,
            effective_palette_directory,
            palette_theater=palette_theater,
            xcc_names_enabled=xcc_names_enabled,
            community_names_enabled=community_names_enabled,
            palette_library=palette_library,
            game_config_version=game_config_version,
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
    game_config_version: str = "yr",
    palette_context: tuple[str, ...] = (),
    cancellation_event: _PaletteCancellationSignal = None,
) -> EntryPreviewResult:
    _check_preview_cancellation(cancellation_event)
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
    file_type = detect_content_type(prefix, metadata.st_size) or suffix
    if not is_previewable_file(path.name, file_type):
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "DocumentPreviewPane",
                "Document preview is not available for this file type.",
            ),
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
        game_config_version=game_config_version,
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
            game_config_version=game_config_version,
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
    game_config_version: str = "yr",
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
        game_config_version=game_config_version,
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
    game_config_version: str = "yr",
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
        game_config_version=game_config_version,
        cancellation_event=cancellation_event,
        palette_context=palette_context or tuple(path.parent.parts),
    )


DEFAULT_SHP_SHADOW_COLOR = "#000000"
SHP_SHADOW_MASK_ALPHA = 128


# @arch mix-browser.normalize-shp-shadow-color utility | en: Normalizes a user-selected SHP shadow RGB color | zh: 规范化用户选择的 SHP 阴影 RGB 颜色
def normalize_shp_shadow_color(value: str) -> str | None:
    if not isinstance(value, str):
        return None
    color = QColor(value.strip())
    if not color.isValid():
        return None
    return color.name(QColor.NameFormat.HexRgb)


def indexed_frame_image(
    frame: IndexedFrame,
    palette: PaletteOption,
    *,
    transparent_zero: bool = False,
    shadow_mask: bool = False,
    shadow_color: str = DEFAULT_SHP_SHADOW_COLOR,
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
        normalized_shadow_color = normalize_shp_shadow_color(shadow_color)
        mask_color = QColor(normalized_shadow_color or DEFAULT_SHP_SHADOW_COLOR)
        mask_color.setAlpha(SHP_SHADOW_MASK_ALPHA)
        color_table[1:] = [mask_color.rgba()] * 255
    image = QImage(
        pixels,
        frame.width,
        frame.height,
        stride,
        QImage.Format.Format_Indexed8,
    ).copy()
    image.setColorTable(color_table)
    return image


# @arch mix-browser.combine-indexed-shp-shadow utility | en: Composites an SHP frame over its corresponding shadow mask | zh: 将 SHP 帧合成到对应的阴影遮罩上
def indexed_shp_frame_with_shadow_image(
    frame: IndexedFrame,
    shadow: IndexedFrame,
    palette: PaletteOption,
    *,
    transparent_zero: bool = False,
    shadow_color: str = DEFAULT_SHP_SHADOW_COLOR,
) -> QImage:
    image = indexed_frame_image(
        shadow,
        palette,
        transparent_zero=transparent_zero,
        shadow_mask=True,
        shadow_color=shadow_color,
    ).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    frame_image = indexed_frame_image(
        frame,
        palette,
        transparent_zero=transparent_zero,
    )
    painter = QPainter(image)
    painter.drawImage(0, 0, frame_image)
    painter.end()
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
) -> tuple[int, int, ShpFrameSequence]:
    return _decode_shp_ts_source(
        _ShpDataSource.from_bytes(data),
        cancellation_event,
    )


def _decode_shp_ts_source(
    source: _ShpDataSource,
    cancellation_event: _PaletteCancellationSignal = None,
) -> tuple[int, int, ShpFrameSequence]:
    _check_preview_cancellation(cancellation_event)
    if source.size < 8:
        raise ValueError(
            QCoreApplication.translate(
                "EntryPreviewPane",
                "The file is not a supported TS/RA2 SHP sprite.",
            )
        )
    header = source.read_range(0, 8, cancellation_event)
    if struct.unpack_from("<H", header, 0)[0] != 0:
        raise ValueError(
            QCoreApplication.translate(
                "EntryPreviewPane",
                "The file is not a supported TS/RA2 SHP sprite.",
            )
        )
    canvas_width, canvas_height, frame_count = struct.unpack_from("<HHH", header, 2)
    if (
        frame_count < 1
        or not 1 <= canvas_width <= 8192
        or not 1 <= canvas_height <= 8192
        or canvas_width * canvas_height > _MAX_IMAGE_PIXELS
    ):
        raise ValueError(
            QCoreApplication.translate(
                "EntryPreviewPane",
                "The SHP frame table or dimensions exceed the preview limit.",
            )
        )
    table_end = 8 + frame_count * 24
    if table_end > source.size:
        raise ValueError(
            QCoreApplication.translate(
                "EntryPreviewPane",
                "The SHP frame table is incomplete.",
            )
        )
    frame_table = source.read_range(8, frame_count * 24, cancellation_event)

    raw_headers: list[tuple[int, int, int, int, int, int, bool]] = []
    for index in range(frame_count):
        _check_preview_cancellation(cancellation_event)
        offset = index * 24
        x, y, width, height = struct.unpack_from("<HHHH", frame_table, offset)
        compression = frame_table[offset + 8]
        frame_offset = struct.unpack_from("<I", frame_table, offset + 20)[0]
        empty_frame = width == 0 and height == 0 and frame_offset == 0
        if (
            (compression > 3 and not empty_frame)
            or width > 8192
            or height > 8192
        ):
            raise ValueError(
                QCoreApplication.translate(
                    "EntryPreviewPane",
                    "The SHP frame header uses unsupported values.",
                )
            )
        if frame_offset and not table_end <= frame_offset < source.size:
            raise ValueError(
                QCoreApplication.translate(
                    "EntryPreviewPane",
                    "A SHP frame offset extends beyond the sprite data.",
                )
            )
        raw_headers.append(
            (x, y, width, height, compression, frame_offset, empty_frame)
        )

    sorted_offsets = sorted({header[5] for header in raw_headers if header[5]})
    next_offsets = {
        offset: (
            sorted_offsets[index + 1]
            if index + 1 < len(sorted_offsets)
            else source.size
        )
        for index, offset in enumerate(sorted_offsets)
    }
    headers = tuple(
        _ShpFrameHeader(
            x,
            y,
            width,
            height,
            compression,
            frame_offset,
            next_offsets.get(frame_offset, source.size),
            empty_frame,
        )
        for x, y, width, height, compression, frame_offset, empty_frame in raw_headers
    )
    return (
        canvas_width,
        canvas_height,
        ShpFrameSequence(source, canvas_width, canvas_height, headers),
    )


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
    game_config_version: str,
    palette_context: tuple[str, ...],
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    try:
        source = _ShpDataSource.from_archive_entry(archive, entry)
        canvas_width, canvas_height, frames = _decode_shp_ts_source(
            source,
            cancellation_event,
        )
        frames.get_frame(0, cancellation_event)
        try:
            has_recognized_shadow_layout = (
                _shp_has_recognized_paired_shadow_layout(
                    frames,
                    cancellation_event,
                )
            )
        except (OSError, ValueError, struct.error):
            has_recognized_shadow_layout = False
    except OSError:
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The SHP sprite is too large or could not be read.",
            ),
        )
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
        has_recognized_shp_shadow_layout=has_recognized_shadow_layout,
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
        game_config_version=game_config_version,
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


def _load_common_image_preview(
    archive: MixArchiveIndex,
    entry: MixEntry,
    asset_type: str,
    cancellation_event: _PaletteCancellationSignal,
) -> EntryPreviewResult:
    data = _read_preview_mix_entry_bytes(
        archive,
        entry,
        max_bytes=_MAX_IMAGE_BYTES,
        cancellation_event=cancellation_event,
    )
    if data is None:
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The image is too large or could not be read.",
            ),
        )

    _check_preview_cancellation(cancellation_event)
    buffer = QBuffer()
    buffer.setData(QByteArray(data))
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The image format is not supported or the image is invalid.",
            ),
        )
    reader = QImageReader(buffer)
    reader.setAutoTransform(True)
    if not reader.canRead():
        buffer.close()
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The image format is not supported or the image is invalid.",
            ),
        )
    dimensions = reader.size()
    if (
        not dimensions.isValid()
        or dimensions.width() <= 0
        or dimensions.height() <= 0
        or dimensions.width() * dimensions.height() > _MAX_IMAGE_PIXELS
    ):
        buffer.close()
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The image dimensions exceed the preview limit or are invalid.",
            ),
        )
    image = reader.read()
    buffer.close()
    _check_preview_cancellation(cancellation_event)
    if image.isNull():
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The image format is not supported or the image is invalid.",
            ),
        )
    if image.width() * image.height() > _MAX_IMAGE_PIXELS:
        return EntryPreviewResult(
            "message",
            message=QCoreApplication.translate(
                "EntryPreviewPane",
                "The image dimensions exceed the preview limit or are invalid.",
            ),
        )
    return EntryPreviewResult(
        "image",
        details=(
            QCoreApplication.translate(
                "EntryPreviewPane",
                "{0} image | {1} x {2}",
            ).format(asset_type.upper(), image.width(), image.height()),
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
    game_config_version: str,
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
        game_config_version=game_config_version,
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
    game_config_version: str = "yr",
    cancellation_event: Event | Callable[[], bool] | None = None,
    custom_palette_options: tuple[PaletteOption, ...] | None = None,
    game_palette_catalog: GamePaletteCatalog | None = None,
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
    game_config = GameConfigVariant({})
    available_game_versions: tuple[str, ...] = ()
    resolved_game_version = (
        game_config_version
        if game_config_version in {"ra2", "yr"}
        else "yr"
    )
    context_game_version = _game_variant_from_archive_context(palette_context)
    if context_game_version is not None:
        resolved_game_version = context_game_version
    has_game_index = False
    if palette_directory is not None:
        if game_palette_catalog is None:
            game_palette_catalog = _load_game_palette_catalog(
                palette_directory,
                cancellation_event=cancellation_event,
            )
        palettes.extend(game_palette_catalog.palettes)
        available_game_versions = game_palette_catalog.available_variants
        if context_game_version is not None:
            available_game_versions = tuple(
                version
                for version in available_game_versions
                if version == context_game_version
            )
        resolved_game_version = game_palette_catalog.resolve_variant(
            resolved_game_version
        )
        game_config = game_palette_catalog.config_for(resolved_game_version)
        art_rules = game_config.art_rules
        has_game_index = True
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
    resolved_rules = _rules_for_asset(
        entry.name or "",
        art_rules,
        rule_index=rule_index,
    )
    entry_stem = Path(entry.name or "").stem.casefold()
    segment_map = game_config.shp_segments or {}
    shp_frame_segments = segment_map.get(entry_stem, ())
    if not result.is_shp:
        shp_frame_segments = ()
    else:
        shp_frame_segments = tuple(
            replace(
                segment,
                exclude_shadow_frames=(
                    result.has_recognized_shp_shadow_layout
                ),
                openings=tuple(
                    replace(
                        opening,
                        exclude_shadow_frames=(
                            result.has_recognized_shp_shadow_layout
                        ),
                    )
                    for opening in segment.openings
                ),
            )
            for segment in shp_frame_segments
        )
    conflict_map = game_config.timing_conflicts or {}
    timing_conflicts = conflict_map.get(entry_stem, ())
    if not timing_conflicts:
        family_stem = _animation_palette_family_stem(entry_stem)
        timing_conflicts = conflict_map.get(family_stem, ())
    asset_kind = resolved_rules.get("_asset_kind")
    playback_kind = resolved_rules.get("_playback_kind")
    timing_context = (
        playback_kind
        if playback_kind in {"particle", "ambiguous"}
        else ""
    )
    has_animation_ranges = any(
        field in resolved_rules
        for field in ("start", "end", "loopstart", "loopend")
    )
    is_animation_art = not timing_context and (
        playback_kind == "animation"
        or asset_kind == "animation"
        or (asset_kind is None and has_animation_ranges)
    )
    animation_timing = (
        parse_animation_timing_rules(
            resolved_rules.get("rate"),
            resolved_rules.get("randomrate"),
            resolved_rules.get("normalized"),
        )
        if result.is_shp and is_animation_art and not timing_conflicts
        else None
    )
    config_sources = (
        (("Rules", game_config.rules_source), ("Art", game_config.art_source))
        if has_game_index
        else ()
    )
    config_contents = (
        (("Rules", game_config.rules_text), ("Art", game_config.art_text))
        if has_game_index
        else ()
    )
    preferred_names = _preferred_palette_names(
        entry.name or "",
        art_rules,
        palette_theater=palette_theater,
        asset_type=entry.file_type or Path(entry.name or "").suffix.lstrip("."),
        resolved_rules=resolved_rules,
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
    # Keep both RA2 and YR candidates available.  The selected game variant
    # only breaks ties between palettes with the same basename; it must not
    # remove cross-version palettes from prefix, family, or rule matching.
    automatic_palettes = _prioritize_same_name_game_variant(
        ordered,
        context_game_version,
    )

    game_rule_palette = None
    for preferred_name in preferred_names:
        for source_group in ("local", "game", "other"):
            game_rule_palette = next(
                (
                    palette
                    for palette in automatic_palettes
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
        game_variant=context_game_version,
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
                    for palette in automatic_palettes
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
            animation_timing=animation_timing,
            animation_timing_context=timing_context,
            animation_game_version=resolved_game_version,
            available_game_versions=available_game_versions,
            animation_config_sources=config_sources,
            animation_config_contents=config_contents,
            animation_config_conflicts=timing_conflicts,
            animation_config_from_index=has_game_index,
            shp_frame_segments=shp_frame_segments,
        )
    return replace(
        result,
        message=None,
        palettes=tuple(ordered),
        default_palette_index=default_palette_index,
        animation_timing=animation_timing,
        animation_timing_context=timing_context,
        animation_game_version=resolved_game_version,
        available_game_versions=available_game_versions,
        animation_config_sources=config_sources,
        animation_config_contents=config_contents,
        animation_config_conflicts=timing_conflicts,
        animation_config_from_index=has_game_index,
        shp_frame_segments=shp_frame_segments,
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
        self._game_palette_catalog: GamePaletteCatalog | None = None
        self._game_palette_names: set[str] = set()
        self._game_palette_exact_stems: set[str] = set()
        self._game_palette_prefix_stems: tuple[str, ...] = ()
        self._game_palette_family_stems: tuple[str, ...] = ()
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
        self._palette_family_cache: dict[str, bool] = {}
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
                    elif self._game_palette_family_exists(asset_stem):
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
                self._game_palette_catalog = GamePaletteCatalog((), {})
            else:
                self._game_palette_catalog = _load_game_palette_catalog(
                    self._palette_directory,
                    cancellation_event=self._cancellation_requested,
                    scan_cancellation_event=self._cancellation_requested,
                )
        if self._game_indexes_ready:
            return

        palettes = self._game_palette_catalog.palettes
        self._game_art_rules = self._game_palette_catalog.config_for(
            self._game_palette_catalog.default_variant
        ).art_rules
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
        self._game_palette_family_stems = tuple(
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

    def _game_palette_family_exists(self, asset_stem: str) -> bool:
        cache = self._palette_family_cache
        if asset_stem in cache:
            return cache[asset_stem]
        for palette_stem in self._game_palette_family_stems:
            self._check_cancelled()
            if (
                _common_prefix_length(asset_stem, palette_stem)
                >= _MIN_PALETTE_FAMILY_PREFIX_LENGTH
            ):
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


# @arch mix-browser.game-palette-catalog-cache-format-expired utility | en: Detects a missing, damaged, or incompatible game palette cache format | zh: 检测游戏色盘缓存格式缺失、损坏或不兼容
def _game_palette_catalog_cache_format_requires_confirmation(
    directory: Path,
) -> bool:
    directory_key = game_palette_catalog_directory_key(directory)
    cache_path = _palette_catalog_cache_path(directory_key)
    if not cache_path.exists():
        return False
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    return (
        not isinstance(payload, dict)
        or payload.get("directory") != directory_key
        or payload.get("version") != _GAME_PALETTE_DISK_CACHE_VERSION
    )


# @arch mix-browser.game-palette-catalog-cache-expired utility | en: Detects a game palette cache that needs an explicit rebuild decision | zh: 检测需要用户明确决定是否重建的游戏色盘缓存
def game_palette_catalog_cache_requires_confirmation(
    directory: Path,
    *,
    target_fingerprint: str | None = None,
    algorithm_fingerprint: str | None = None,
) -> bool:
    if _game_palette_catalog_cache_format_requires_confirmation(directory):
        return True
    directory_key = game_palette_catalog_directory_key(directory)
    cache_path = _palette_catalog_cache_path(directory_key)
    if not cache_path.exists():
        return False
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True
    if (
        not isinstance(payload, dict)
        or payload.get("directory") != directory_key
        or payload.get("version") != _GAME_PALETTE_DISK_CACHE_VERSION
    ):
        return True
    if target_fingerprint is None:
        target_fingerprint = _game_palette_catalog_target_fingerprint(directory)
    if algorithm_fingerprint is None:
        algorithm_fingerprint = _game_palette_catalog_algorithm_fingerprint()
    return (
        target_fingerprint is None
        or payload.get("target_fingerprint") != target_fingerprint
        or payload.get("algorithm_fingerprint") != algorithm_fingerprint
    )


def allow_game_palette_catalog_stale_read(directory: Path) -> None:
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        _GAME_PALETTE_STALE_CACHE_ALLOWED.add(directory_key)
        _GAME_PALETTE_GENERATIONS[directory_key] = (
            _GAME_PALETTE_GENERATIONS.get(directory_key, 0) + 1
        )
        for cache_key in tuple(_GAME_PALETTE_CACHE):
            if cache_key[0] == directory_key:
                del _GAME_PALETTE_CACHE[cache_key]


class GamePaletteCatalogCacheExpiredError(RuntimeError):
    pass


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
    target_fingerprint: str | None,
    algorithm_fingerprint: str,
    *,
    allow_stale_read: bool = False,
) -> tuple[
    GamePaletteCatalog,
    bool,
] | None:
    cache_path = _palette_catalog_cache_path(directory_key)
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return None
        cache_version = int(payload["version"])
        if (
            cache_version
            not in {*range(21, 37), _GAME_PALETTE_DISK_CACHE_VERSION}
            or payload.get("directory") != directory_key
            or (
                cache_version == _GAME_PALETTE_DISK_CACHE_VERSION
                and not allow_stale_read
                and (
                    target_fingerprint is None
                    or payload.get("target_fingerprint") != target_fingerprint
                    or payload.get("algorithm_fingerprint") != algorithm_fingerprint
                )
            )
            or (
                cache_version != _GAME_PALETTE_DISK_CACHE_VERSION
                and not allow_stale_read
            )
        ):
            return None
        legacy_segment_schema = (
            cache_version < 21
        )
        has_segment_timing = cache_version >= 22
        has_timing_sources = cache_version >= 23
        has_cycle_timing = cache_version >= 24
        has_loop_counts = cache_version >= 33
        has_config_text = cache_version >= 35
        has_segment_total_duration = cache_version >= 36
        has_segment_shadow_policy = cache_version >= 37
        raw_palettes = payload["palettes"]
        raw_variants = payload["variants"]
        if not isinstance(raw_palettes, list) or not isinstance(raw_variants, dict):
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
        variants: dict[str, GameConfigVariant] = {}
        needs_update = False
        for variant, raw_config in raw_variants.items():
            if variant not in {"ra2", "yr"} or not isinstance(raw_config, dict):
                continue
            raw_rules = raw_config.get("art_rules")
            if not isinstance(raw_rules, dict):
                return None
            rules = {
                str(section): {
                    str(field): str(value)
                    for field, value in fields.items()
                }
                for section, fields in raw_rules.items()
                if isinstance(fields, dict)
            }
            raw_conflicts = raw_config.get("timing_conflicts", {})
            if not isinstance(raw_conflicts, dict):
                return None
            conflicts: dict[str, tuple[GameConfigConflict, ...]] = {}
            for stem, records in raw_conflicts.items():
                if not isinstance(records, list):
                    return None
                parsed_records = []
                for record in records:
                    if not isinstance(record, list) or len(record) != 4:
                        return None
                    parsed_records.append(
                        GameConfigConflict(
                            str(record[0]),
                            str(record[1]),
                            str(record[2]),
                            str(record[3]),
                        )
                    )
                conflicts[str(stem)] = tuple(parsed_records)

            raw_segments = raw_config.get("shp_segments")
            if not isinstance(raw_segments, dict):
                return None
            segments: dict[str, tuple[ShpFrameSegment, ...]] = {}
            for stem, records in raw_segments.items():
                if not isinstance(stem, str) or not isinstance(records, list):
                    return None
                parsed_segments = []
                for record in records:
                    if (
                        not isinstance(record, list)
                        or len(record)
                        != (
                            18
                            if has_segment_shadow_policy
                            else 17
                            if has_segment_total_duration
                            else 7
                            if legacy_segment_schema
                            else 16
                            if has_cycle_timing and has_loop_counts
                            else 15
                            if has_cycle_timing
                            else 13
                            if has_timing_sources
                            else 10
                            if has_segment_timing
                            else 8
                        )
                        or not isinstance(record[0], str)
                        or any(
                            not isinstance(record[index], int)
                            or isinstance(record[index], bool)
                            for index in range(1, 5)
                        )
                        or not isinstance(record[5], str)
                        or not isinstance(record[6], str)
                        or (
                            not legacy_segment_schema
                            and not isinstance(record[7], list)
                        )
                        or (
                            has_segment_timing
                            and (
                                record[8] is not None
                                and (
                                    not isinstance(record[8], int)
                                    or isinstance(record[8], bool)
                                    or record[8] < 0
                                )
                                or not isinstance(record[9], bool)
                            )
                        )
                        or (
                            has_cycle_timing
                            and (
                                record[13] is not None
                                and (
                                    not isinstance(record[13], int)
                                    or isinstance(record[13], bool)
                                    or record[13] <= 0
                                )
                                or not isinstance(record[14], str)
                            )
                        )
                        or (
                            has_loop_counts
                            and (
                                record[15] is not None
                                and (
                                    not isinstance(record[15], int)
                                    or isinstance(record[15], bool)
                                )
                            )
                        )
                        or (
                            has_segment_total_duration
                            and record[16] is not None
                            and not isinstance(record[16], str)
                        )
                        or (
                            has_segment_shadow_policy
                            and not isinstance(record[17], bool)
                        )
                    ):
                        return None
                    (
                        name,
                        start,
                        count,
                        facing_step,
                        facing_count,
                        section,
                        key,
                    ) = record[:7]
                    if (
                        start < 0
                        or count == 0
                        or count < -1
                        or facing_step < 0
                        or facing_count < 1
                        or facing_count > 64
                    ):
                        return None
                    openings = []
                    raw_openings = [] if legacy_segment_schema else record[7]
                    for opening in raw_openings:
                        if (
                            not isinstance(opening, list)
                            or len(opening)
                            != (
                                17
                                if has_segment_shadow_policy
                                else 16
                                if has_segment_total_duration
                                else 15
                                if has_cycle_timing and has_loop_counts
                                else 14
                                if has_cycle_timing
                                else 12
                                if has_timing_sources
                                else 9
                                if has_segment_timing
                                else 7
                            )
                            or not isinstance(opening[0], str)
                            or any(
                                not isinstance(opening[index], int)
                                or isinstance(opening[index], bool)
                                for index in range(1, 5)
                            )
                            or not isinstance(opening[5], str)
                            or not isinstance(opening[6], str)
                            or (
                                has_segment_timing
                                and (
                                    opening[7] is not None
                                    and (
                                        not isinstance(opening[7], int)
                                        or isinstance(opening[7], bool)
                                        or opening[7] < 0
                                    )
                                    or not isinstance(opening[8], bool)
                                )
                            )
                            or (
                                has_cycle_timing
                                and (
                                    opening[12] is not None
                                    and (
                                        not isinstance(opening[12], int)
                                        or isinstance(opening[12], bool)
                                        or opening[12] <= 0
                                    )
                                    or not isinstance(opening[13], str)
                                )
                            )
                            or (
                                has_loop_counts
                                and (
                                    opening[14] is not None
                                    and (
                                        not isinstance(opening[14], int)
                                        or isinstance(opening[14], bool)
                                    )
                                )
                            )
                            or (
                                has_segment_total_duration
                                and opening[15] is not None
                                and not isinstance(opening[15], str)
                            )
                            or (
                                has_segment_shadow_policy
                                and not isinstance(opening[16], bool)
                            )
                        ):
                            return None
                        (
                            opening_name,
                            opening_start,
                            opening_count,
                            opening_facing_step,
                            opening_facing_count,
                            opening_section,
                            opening_key,
                        ) = opening[:7]
                        if (
                            opening_start < 0
                            or opening_count <= 0
                            or opening_facing_step < 0
                            or not 1 <= opening_facing_count <= 64
                        ):
                            return None
                        openings.append(
                            ShpFrameSegmentOpening(
                                opening_name,
                                opening_start,
                                opening_count,
                                opening_facing_step,
                                opening_facing_count,
                                opening_section,
                                opening_key,
                                opening[7] if has_segment_timing else None,
                                opening[8] if has_segment_timing else False,
                                str(opening[9]) if has_timing_sources else (
                                    "infantry-sequence"
                                    if has_segment_timing and opening[7] is not None
                                    else ""
                                ),
                                str(opening[10]) if has_timing_sources else "",
                                str(opening[11]) if has_timing_sources else "",
                                opening[12] if has_cycle_timing else None,
                                str(opening[13]) if has_cycle_timing else "",
                                opening[14] if has_loop_counts else None,
                                Fraction(opening[15])
                                if has_segment_total_duration
                                and opening[15] is not None
                                else None,
                                opening[16]
                                if has_segment_shadow_policy
                                else False,
                            )
                        )
                    parsed_segments.append(
                        ShpFrameSegment(
                            name,
                            start,
                            count,
                            facing_step,
                            facing_count,
                            section,
                            key,
                            tuple(openings),
                            record[8] if has_segment_timing else None,
                            record[9] if has_segment_timing else False,
                            str(record[10]) if has_timing_sources else (
                                "infantry-sequence"
                                if has_segment_timing and record[8] is not None
                                else ""
                            ),
                            str(record[11]) if has_timing_sources else "",
                            str(record[12]) if has_timing_sources else "",
                            record[13] if has_cycle_timing else None,
                            str(record[14]) if has_cycle_timing else "",
                            record[15] if has_loop_counts else None,
                            Fraction(record[16])
                            if has_segment_total_duration
                            and record[16] is not None
                            else None,
                            record[17]
                            if has_segment_shadow_policy
                            else False,
                        )
                    )
                segments[stem] = tuple(parsed_segments)

            rule_index_cached = False
            use_categories_cached = False
            if (
                rules
                and raw_config.get("game_art_rule_index_version")
                == _GAME_ART_RULE_INDEX_DISK_CACHE_VERSION
            ):
                rule_index = _parse_persisted_game_art_rule_index(
                    raw_config.get("game_art_rule_index"),
                    rules,
                )
                if rule_index is not None:
                    _cache_game_art_rule_index(rules, rule_index)
                    rule_index_cached = True
            if (
                rules
                and raw_config.get("palette_use_categories_version")
                == _PALETTE_USE_CATEGORY_DISK_CACHE_VERSION
            ):
                use_categories = _parse_persisted_palette_use_categories(
                    raw_config.get("palette_use_categories")
                )
                if use_categories is not None:
                    _cache_palette_use_categories(rules, use_categories)
                    use_categories_cached = True
            needs_update = needs_update or bool(rules) and not (
                rule_index_cached and use_categories_cached
            )
            if legacy_segment_schema:
                needs_update = False
            variants[variant] = GameConfigVariant(
                rules,
                str(raw_config.get("rules_source", "")),
                str(raw_config.get("art_source", "")),
                conflicts,
                segments,
                str(raw_config.get("rules_text", "")) if has_config_text else "",
                str(raw_config.get("art_text", "")) if has_config_text else "",
            )
        catalog = GamePaletteCatalog(tuple(palettes), variants)
        return catalog, needs_update
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def _write_persisted_palette_catalog(
    directory_key: str,
    catalog: GamePaletteCatalog,
    target_fingerprint: str,
    algorithm_fingerprint: str,
) -> None:
    cache_path = _palette_catalog_cache_path(directory_key)
    payload = {
        "version": _GAME_PALETTE_DISK_CACHE_VERSION,
        "directory": directory_key,
        "target_fingerprint": target_fingerprint,
        "algorithm_fingerprint": algorithm_fingerprint,
        "palettes": [
            {
                "name": palette.name,
                "colors": palette.colors,
                "color_count": palette.color_count,
                "source": palette.source,
                "group": palette.group,
                "asset_pattern": palette.asset_pattern,
            }
            for palette in catalog.palettes
        ],
        "variants": {},
    }
    for variant, config in catalog.variants.items():
        raw_config: dict[str, object] = {
            "art_rules": config.art_rules,
            "rules_source": config.rules_source,
            "art_source": config.art_source,
            "rules_text": config.rules_text,
            "art_text": config.art_text,
            "timing_conflicts": {
                stem: [
                    [
                        conflict.config_kind,
                        conflict.conflict_kind,
                        conflict.section,
                        conflict.key,
                    ]
                    for conflict in conflicts
                ]
                for stem, conflicts in (config.timing_conflicts or {}).items()
            },
            "shp_segments": {
                stem: [
                    [
                        segment.name,
                        segment.start_frame,
                        segment.frame_count,
                        segment.facing_frame_step,
                        segment.facing_count,
                        segment.source_section,
                        segment.source_key,
                        [
                            [
                                opening.name,
                                opening.start_frame,
                                opening.frame_count,
                                opening.facing_frame_step,
                                opening.facing_count,
                                opening.source_section,
                                opening.source_key,
                                opening.frame_delay_ticks,
                                opening.frame_delay_normalized,
                                opening.timing_kind,
                                opening.timing_source_section,
                                opening.timing_source_key,
                                opening.cycle_interval_ticks,
                                opening.cycle_group,
                                opening.loop_count,
                                (
                                    str(opening.total_duration_ticks)
                                    if opening.total_duration_ticks is not None
                                    else None
                                ),
                                opening.exclude_shadow_frames,
                            ]
                            for opening in segment.openings
                        ],
                        segment.frame_delay_ticks,
                        segment.frame_delay_normalized,
                        segment.timing_kind,
                        segment.timing_source_section,
                        segment.timing_source_key,
                        segment.cycle_interval_ticks,
                        segment.cycle_group,
                        segment.loop_count,
                        (
                            str(segment.total_duration_ticks)
                            if segment.total_duration_ticks is not None
                            else None
                        ),
                        segment.exclude_shadow_frames,
                    ]
                    for segment in segments
                ]
                for stem, segments in (config.shp_segments or {}).items()
            },
            "palette_use_categories_version": (
                _PALETTE_USE_CATEGORY_DISK_CACHE_VERSION
            ),
            "palette_use_categories": _palette_use_categories(config.art_rules),
        }
        rule_index = _get_game_art_rule_index(config.art_rules)
        persisted_rule_index = _serialize_game_art_rule_index(
            rule_index,
            config.art_rules,
        )
        if persisted_rule_index is not None:
            raw_config["game_art_rule_index_version"] = (
                _GAME_ART_RULE_INDEX_DISK_CACHE_VERSION
            )
            raw_config["game_art_rule_index"] = persisted_rule_index
        payload["variants"][variant] = raw_config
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
    except (OSError, TypeError, ValueError) as exc:
        _LOGGER.warning(
            "Could not persist the game palette catalog cache at %s: %s",
            cache_path,
            exc,
        )
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


def game_palette_catalog_is_ready_or_loading(directory: Path) -> bool:
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        generation = _GAME_PALETTE_GENERATIONS.get(directory_key, 0)
        return (
            any(key[:2] == (directory_key, generation) for key in _GAME_PALETTE_CACHE)
            or any(key[:2] == (directory_key, generation) for key in _GAME_PALETTE_INFLIGHT)
            or directory_key in _GAME_PALETTE_SCHEDULED
        )


def mark_game_palette_catalog_scheduled(directory: Path) -> None:
    directory_key = game_palette_catalog_directory_key(directory)
    with _GAME_PALETTE_CACHE_LOCK:
        generation = _GAME_PALETTE_GENERATIONS.get(directory_key, 0)
        if (
            not any(key[:2] == (directory_key, generation) for key in _GAME_PALETTE_CACHE)
            and not any(key[:2] == (directory_key, generation) for key in _GAME_PALETTE_INFLIGHT)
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
    target_fingerprint: str | None = None,
    algorithm_fingerprint: str | None = None,
    use_persisted_cache: bool = True,
    on_loading_started: Callable[[], None] | None = None,
) -> GamePaletteCatalog:
    _check_palette_cancellation(cancellation_event)
    normalized_directory = _normalized_palette_directory(directory)
    directory_key = game_palette_catalog_directory_key(directory)
    if target_fingerprint is None:
        target_fingerprint = _game_palette_catalog_target_fingerprint(
            normalized_directory
        )
    if algorithm_fingerprint is None:
        algorithm_fingerprint = _game_palette_catalog_algorithm_fingerprint()
    with _GAME_PALETTE_CACHE_LOCK:
        _check_palette_cancellation(cancellation_event)
        generation = _GAME_PALETTE_GENERATIONS.get(directory_key, 0)
        cache_key = (directory_key, generation, target_fingerprint or "")
        cached = _GAME_PALETTE_CACHE.get(cache_key)
    if cached is not None:
        for config in cached.variants.values():
            _get_game_art_rule_index(config.art_rules)
        return cached

    with _GAME_PALETTE_CACHE_LOCK:
        stale_cache_was_accepted = (
            directory_key in _GAME_PALETTE_STALE_CACHE_ALLOWED
        )
    cache_requires_confirmation = (
        use_persisted_cache
        and game_palette_catalog_cache_requires_confirmation(
            directory,
            target_fingerprint=target_fingerprint,
            algorithm_fingerprint=algorithm_fingerprint,
        )
    )
    stale_cache_read_only = (
        cache_requires_confirmation and stale_cache_was_accepted
    )
    if cache_requires_confirmation and not stale_cache_read_only:
        return GamePaletteCatalog((), {})

    with _GAME_PALETTE_CACHE_LOCK:
        _check_palette_cancellation(cancellation_event)
        generation = _GAME_PALETTE_GENERATIONS.get(directory_key, 0)
        cache_key = (directory_key, generation, target_fingerprint or "")
        cached = _GAME_PALETTE_CACHE.get(cache_key)
        if cached is not None:
            for config in cached.variants.values():
                _get_game_art_rule_index(config.art_rules)
            return cached
        pending = _GAME_PALETTE_INFLIGHT.get(cache_key)
        owns_scan = pending is None
        if pending is None:
            pending = Future()
            _GAME_PALETTE_INFLIGHT[cache_key] = pending

    if owns_scan:
        try:
            persisted_catalog = (
                _read_persisted_palette_catalog(
                    directory_key,
                    target_fingerprint,
                    algorithm_fingerprint,
                    allow_stale_read=stale_cache_read_only,
                )
                if use_persisted_cache
                else None
            )
            loading_required = (
                persisted_catalog is None and not stale_cache_read_only
            )
            if persisted_catalog is not None:
                loading_required = persisted_catalog[1]
            if loading_required and on_loading_started is not None:
                on_loading_started()
            if persisted_catalog is None:
                if stale_cache_read_only:
                    result = GamePaletteCatalog((), {})
                    persisted_snapshot_needs_update = False
                else:
                    persisted_snapshot_needs_update = True
                    # Palette discovery stays independent of the UI's name-source filters.
                    if normalized_directory.is_dir():
                        result = _build_game_palette_catalog(
                            normalized_directory,
                            xcc_names_enabled=True,
                            community_names_enabled=True,
                            cancellation_event=scan_cancellation_event,
                        )
                    else:
                        result = GamePaletteCatalog((), {})
            else:
                result, persisted_snapshot_needs_update = persisted_catalog
            _check_palette_cancellation(scan_cancellation_event)
            for config in result.variants.values():
                _get_game_art_rule_index(config.art_rules)
                _palette_use_categories(config.art_rules)
            _check_palette_cancellation(cancellation_event)
            current_target_fingerprint = (
                _game_palette_catalog_target_fingerprint(normalized_directory)
                if persisted_snapshot_needs_update
                else target_fingerprint
            )
        except BaseException as exc:
            with _GAME_PALETTE_CACHE_LOCK:
                _GAME_PALETTE_INFLIGHT.pop(cache_key, None)
                pending.set_exception(exc)
            raise
        with _GAME_PALETTE_CACHE_LOCK:
            _GAME_PALETTE_INFLIGHT.pop(cache_key, None)
            if _GAME_PALETTE_GENERATIONS.get(directory_key, 0) == generation:
                fingerprint_is_stable = (
                    target_fingerprint is not None
                    and current_target_fingerprint == target_fingerprint
                )
                if fingerprint_is_stable or stale_cache_read_only:
                    _GAME_PALETTE_CACHE[cache_key] = result
                if (
                    persisted_snapshot_needs_update
                    and fingerprint_is_stable
                    and not stale_cache_read_only
                ):
                    _write_persisted_palette_catalog(
                        directory_key,
                        result,
                        target_fingerprint,
                        algorithm_fingerprint,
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
    on_cache_check_completed: Callable[[], None] | None = None,
    on_loading_started: Callable[[], None] | None = None,
) -> GamePaletteCatalog:
    try:
        _check_palette_cancellation(cancellation_event)
        if _game_palette_catalog_cache_format_requires_confirmation(directory):
            raise GamePaletteCatalogCacheExpiredError(
                "The game palette cache version is outdated."
            )
        target_fingerprint = _game_palette_catalog_target_fingerprint(
            _normalized_palette_directory(directory)
        )
        algorithm_fingerprint = _game_palette_catalog_algorithm_fingerprint()
        if game_palette_catalog_cache_requires_confirmation(
            directory,
            target_fingerprint=target_fingerprint,
            algorithm_fingerprint=algorithm_fingerprint,
        ):
            raise GamePaletteCatalogCacheExpiredError(
                "The game palette cache inputs have changed."
            )
        _check_palette_cancellation(cancellation_event)
        if on_cache_check_completed is not None:
            on_cache_check_completed()
        return _load_game_palette_catalog(
            directory,
            cancellation_event=cancellation_event,
            scan_cancellation_event=cancellation_event,
            target_fingerprint=target_fingerprint,
            algorithm_fingerprint=algorithm_fingerprint,
            on_loading_started=on_loading_started,
        )
    finally:
        clear_game_palette_catalog_scheduled(directory)


# @arch mix-browser.cached-game-palette-catalog service | en: Reads the persisted game palette catalog without checking or rebuilding its inputs | zh: 只读取持久化游戏色盘缓存，不检查输入也不重建缓存
def load_cached_game_palette_catalog(
    directory: Path,
) -> GamePaletteCatalog | None:
    """Read the on-disk catalog for developer diagnostics without a rescan."""
    directory_key = game_palette_catalog_directory_key(directory)
    result = _read_persisted_palette_catalog(
        directory_key,
        None,
        "",
        allow_stale_read=True,
    )
    return result[0] if result is not None else None


# @arch mix-browser.refresh-game-palette-catalog service | en: Rebuilds and caches palette data for a game directory | zh: 重建并缓存游戏目录的色盘数据
def refresh_game_palette_catalog(
    directory: Path,
    *,
    cancellation_event: Event | None = None,
) -> GamePaletteCatalog:
    invalidate_game_palette_catalog(directory)
    catalog = _load_game_palette_catalog(
        directory,
        cancellation_event=cancellation_event,
        scan_cancellation_event=cancellation_event,
        use_persisted_cache=False,
    )
    with _GAME_PALETTE_CACHE_LOCK:
        _GAME_PALETTE_STALE_CACHE_ALLOWED.discard(
            game_palette_catalog_directory_key(directory)
        )
    return catalog


def _build_game_palette_catalog(
    directory: Path,
    *,
    xcc_names_enabled: bool,
    community_names_enabled: bool,
    cancellation_event: _PaletteCancellationSignal = None,
) -> GamePaletteCatalog:
    palettes: list[PaletteOption] = []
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
    variants: dict[str, GameConfigVariant] = {}
    for variant in ("ra2", "yr"):
        _check_palette_cancellation(cancellation_event)
        game_config_files = _load_game_palette_config_files(
            directory,
            session,
            variant,
            cancellation_event=cancellation_event,
        )
        if not game_config_files:
            continue
        art_rules, timing_conflicts, shp_segments = _read_game_art_palette_rules(
            game_config_files.get("rules"),
            game_config_files.get("art"),
        )
        rules_file = game_config_files.get("rules")
        art_file = game_config_files.get("art")
        variants[variant] = GameConfigVariant(
            art_rules,
            rules_file.source if rules_file is not None else "",
            art_file.source if art_file is not None else "",
            timing_conflicts,
            shp_segments,
            _decode_game_config_text(rules_file.data)
            if rules_file is not None
            else "",
            _decode_game_config_text(art_file.data)
            if art_file is not None
            else "",
        )
    return GamePaletteCatalog(tuple(unique.values()), variants)


# @arch mix-browser.game-config-file-loader service | en: Reads one version's highest-priority Rules and Art sources | zh: 读取指定版本优先级最高的 Rules 与 Art 来源
def _load_game_palette_config_files(
    directory: Path,
    session: MixArchiveLoadSession,
    variant: str,
    *,
    cancellation_event: _PaletteCancellationSignal = None,
) -> dict[str, _GameConfigFile]:
    try:
        root_entries = tuple(directory.iterdir())
    except OSError:
        return {}
    entries_by_name = {
        path.name.casefold(): path
        for path in root_entries
        if path.is_file()
    }
    root_mix_paths = {
        path.name.casefold(): path
        for path in root_entries
        if path.is_file() and path.suffix.casefold() == ".mix"
    }
    if variant not in _GAME_CONFIG_FILE_PAIRS:
        return {}
    names = set(entries_by_name)
    if variant == "yr":
        present = any(
            name in {"ra2md.mix", "rulesmd.ini", "artmd.ini"}
            or re.fullmatch(r"expandmd[0-9]{2}\.mix", name)
            for name in names
        )
    else:
        present = any(
            name in {"ra2.mix", "rules.ini", "art.ini"}
            or re.fullmatch(r"expand[0-9]{2}\.mix", name)
            for name in names
        )
    if not present:
        return {}

    rules_name, art_name = _GAME_CONFIG_FILE_PAIRS[variant]
    primary_name = "ra2md.mix" if variant == "yr" else "ra2.mix"
    expansion_prefix = "expandmd" if variant == "yr" else "expand"
    expansion_paths = [
        path
        for name, path in root_mix_paths.items()
        if re.fullmatch(rf"{expansion_prefix}[0-9]{{2}}\.mix", name)
    ]
    if variant == "yr" and not expansion_paths:
        expansion_prefix = "expand"
        expansion_paths = [
            path
            for name, path in root_mix_paths.items()
            if re.fullmatch(r"expand[0-9]{2}\.mix", name)
        ]
    expansion_paths.sort(key=_game_mix_priority)

    _check_palette_cancellation(cancellation_event)
    primary_path = root_mix_paths.get(primary_name)
    primary_archive = None
    if primary_path is not None:
        try:
            primary_archive = session.load(primary_path)
        except (OSError, ValueError):
            primary_archive = None

    local_name = "localmd.mix" if variant == "yr" else "local.mix"
    local_archive = None
    # Arbitrary nested MIX files are not part of the game-defined config chain.
    if primary_archive is not None:
        local_entry = _find_named_mix_entry(primary_archive, local_name)
        if local_entry is not None:
            try:
                local_archive = session.load_nested(primary_archive, local_entry)
            except (OSError, ValueError):
                local_archive = None

    expansion_archives: list[tuple[MixArchiveIndex, Path]] = []
    for path in expansion_paths:
        _check_palette_cancellation(cancellation_event)
        try:
            expansion_archives.append((session.load(path), path))
        except (OSError, ValueError):
            continue

    # Root loose files win. In MIX files, expansion archives precede the main
    # archive, whose recognized local child is checked last.
    archives = [
        (archive, source)
        for archive, source in (
            *((archive, str(path)) for archive, path in expansion_archives),
            (primary_archive, str(primary_path) if primary_path is not None else ""),
            (
                local_archive,
                f"{primary_path}!{local_name}" if primary_path is not None else "",
            ),
        )
        if archive is not None
    ]
    selected: dict[str, _GameConfigFile] = {}
    for category, filename in (("rules", rules_name), ("art", art_name)):
        loose_path = entries_by_name.get(filename.casefold())
        if loose_path is not None:
            try:
                if loose_path.stat().st_size <= 8 * 1024 * 1024:
                    selected[category] = _GameConfigFile(
                        loose_path.read_bytes(),
                        str(loose_path),
                    )
                    continue
            except OSError:
                pass

        for archive, archive_source in archives:
            _check_palette_cancellation(cancellation_event)
            entry = _find_named_mix_entry(archive, filename)
            if entry is None:
                continue
            data = _read_preview_mix_entry_bytes(
                archive,
                entry,
                max_bytes=_MAX_GAME_RULE_CONFIG_BYTES,
                cancellation_event=cancellation_event,
            )
            if data is None:
                continue
            selected[category] = _GameConfigFile(
                data,
                f"{archive_source}!{filename}",
            )
            break
    return selected

def _find_named_mix_entry(
    archive: MixArchiveIndex,
    name: str,
) -> MixEntry | None:
    expected_name = name.casefold()
    return next(
        (
            entry
            for entry in archive.entries
            if Path((entry.name or "").replace("\\", "/")).name.casefold()
            == expected_name
        ),
        None,
    )


# @arch mix-browser.game-art-rule-parser utility | en: Links Rules entries to exact Art sections, skips ambiguous entries, and derives palette categories | zh: 将 Rules 条目关联到大小写严格匹配的 Art 节，跳过存在歧义的项目并推断色盘类别
def _read_game_art_palette_rules(
    rules_config: _GameConfigFile | None,
    art_config: _GameConfigFile | None,
) -> tuple[
    dict[str, dict[str, str]],
    dict[str, tuple[GameConfigConflict, ...]],
    dict[str, tuple[ShpFrameSegment, ...]],
]:
    rules: dict[str, dict[str, str]] = {}
    animation_art_sections: set[str] = set()
    projectile_names: set[str] = set()
    particle_names: set[str] = set()

    def parse_config(
        config_file: _GameConfigFile | None,
    ) -> tuple[
        dict[str, dict[str, str]],
        str,
        frozenset[str],
        dict[str, frozenset[str]],
    ]:
        if config_file is None or not config_file.data:
            return {}, "", frozenset(), {}
        text = _decode_game_config_text(config_file.data)

        # Repeated names count even when the key value or section body is empty.
        section_counts: dict[str, int] = {}
        key_counts: dict[str, dict[str, int]] = {}
        current_section = ""
        current_option = False
        previous_indent = 0
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith((";", "#", "//")):
                continue
            indent = len(line) - len(line.lstrip())
            if stripped.startswith("[") and "]" in stripped:
                current_section = stripped[1 : stripped.index("]")].strip()
                section_counts[current_section] = (
                    section_counts.get(current_section, 0) + 1
                )
                current_option = False
                previous_indent = indent
                continue
            if current_option and indent > previous_indent:
                continue
            if current_section:
                key = (
                    line.split("=", 1)[0].strip()
                    if "=" in line
                    else stripped
                ).casefold()
                if key:
                    section_keys = key_counts.setdefault(current_section, {})
                    section_keys[key] = section_keys.get(key, 0) + 1
                current_option = bool(key)
                previous_indent = indent
            else:
                current_option = False
                previous_indent = indent
        duplicate_sections = frozenset(
            section for section, count in section_counts.items() if count > 1
        )
        duplicate_keys = {
            section: frozenset(key for key, count in keys.items() if count > 1)
            for section, keys in key_counts.items()
            if any(count > 1 for count in keys.values())
        }

        parser = configparser.ConfigParser(
            interpolation=None,
            strict=False,
            allow_no_value=True,
            delimiters=("=",),
            comment_prefixes=(";", "#", "//"),
            inline_comment_prefixes=(";",),
        )
        parser.optionxform = str
        try:
            parser.read_string(text)
        except configparser.Error:
            return {}, text, duplicate_sections, duplicate_keys
        sections: dict[str, dict[str, str]] = {}
        for section in parser.sections():
            if section in duplicate_sections:
                continue
            sections[section] = {
                field: (value or "").strip()
                for field, value in parser.items(section)
                if field.casefold() not in duplicate_keys.get(section, ())
            }
        return sections, text, duplicate_sections, duplicate_keys

    (
        rules_sections,
        rules_text,
        duplicate_rules_sections,
        duplicate_rules_keys,
    ) = parse_config(rules_config)
    (
        art_sections,
        _art_text,
        duplicate_art_sections,
        duplicate_art_keys,
    ) = parse_config(art_config)
    rules_sections_by_folded_name: dict[str, list[str]] = {}
    for section in rules_sections:
        rules_sections_by_folded_name.setdefault(section.casefold(), []).append(section)

    def find_rules_section(name: str) -> str | None:
        if name in rules_sections:
            return name
        candidates = rules_sections_by_folded_name.get(name.casefold(), ())
        return candidates[0] if len(candidates) == 1 else None

    def reference_names(value: str) -> tuple[str, ...]:
        return tuple(
            name
            for part in value.split(",")
            if (name := part.split(";", 1)[0].strip().strip("\"'"))
        )

    art_rules: dict[str, dict[str, str]] = {}
    art_fields_by_exact_name: dict[str, dict[str, str]] = {}
    for section, section_fields in art_sections.items():
        normalized_fields = {
            field.casefold(): value
            for field, value in section_fields.items()
        }
        art_fields_by_exact_name[section] = normalized_fields
        art_rules.setdefault(section.casefold(), normalized_fields)

    # Rules.Image names an Art section. Keep this link exact and separate from
    # the Art fields; Rules and Art sections are not INI override layers.
    rules_to_art: dict[str, str] = {}
    for section, section_fields in rules_sections.items():
        art_section_name = (
            section_fields["Image"] if "Image" in section_fields else section
        )
        if (
            art_section_name in art_sections
            or art_section_name in duplicate_art_sections
        ):
            rules_to_art[section] = art_section_name

    timing_conflicts: dict[str, list[GameConfigConflict]] = {}

    def add_timing_conflict(stem: str, conflict: GameConfigConflict) -> None:
        if stem:
            conflicts = timing_conflicts.setdefault(stem.casefold(), [])
            if conflict not in conflicts:
                conflicts.append(conflict)

    ambiguous_image_targets: dict[str, set[str]] = {}
    current_rules_section = ""
    for line in rules_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith((";", "#", "//")):
            continue
        if stripped.startswith("[") and "]" in stripped:
            current_rules_section = stripped[1 : stripped.index("]")].strip()
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip().casefold() != "image":
            continue
        if (
            current_rules_section not in duplicate_rules_sections
            and "image" not in duplicate_rules_keys.get(current_rules_section, ())
        ):
            continue
        target = value.split(";", 1)[0].strip().strip("\"'")
        if target:
            ambiguous_image_targets.setdefault(
                current_rules_section,
                set(),
            ).add(target)

    for section in duplicate_rules_sections:
        conflict = GameConfigConflict("rules", "section", section)
        add_timing_conflict(
            section,
            conflict,
        )
        for target in ambiguous_image_targets.get(section, ()):
            add_timing_conflict(target, conflict)
    for section, keys in duplicate_rules_keys.items():
        if "image" in keys:
            conflict = GameConfigConflict("rules", "key", section, "Image")
            add_timing_conflict(
                section,
                conflict,
            )
            for target in ambiguous_image_targets.get(section, ()):
                add_timing_conflict(target, conflict)

    for section in duplicate_art_sections:
        conflict = GameConfigConflict("art", "section", section)
        add_timing_conflict(section, conflict)
        for rules_section, art_section in rules_to_art.items():
            if art_section == section:
                add_timing_conflict(rules_section, conflict)
    for section, keys in duplicate_art_keys.items():
        timing_keys = keys & {"rate", "randomrate", "normalized"}
        for key in timing_keys:
            conflict = GameConfigConflict(
                "art",
                "key",
                section,
                {"rate": "Rate", "randomrate": "RandomRate", "normalized": "Normalized"}[key],
            )
            add_timing_conflict(section, conflict)
            for rules_section, art_section in rules_to_art.items():
                if art_section == section:
                    add_timing_conflict(rules_section, conflict)

    def mark_asset_kind(stem: str, kind: str) -> None:
        if not stem:
            return
        section_rules = rules.setdefault(stem.casefold(), {})
        previous = section_rules.get("_asset_kind")
        if previous is None:
            section_rules["_asset_kind"] = kind
        elif previous != kind:
            section_rules["_asset_kind"] = "ambiguous"

    def mark_asset_playback_kind(stem: str, kind: str) -> None:
        if not stem:
            return
        section_rules = rules.setdefault(stem.casefold(), {})
        previous = section_rules.get("_playback_kind")
        if previous is None:
            section_rules["_playback_kind"] = kind
        elif previous != kind:
            section_rules["_playback_kind"] = "ambiguous"

    def mark_asset_palette_kind(stem: str, kind: str) -> None:
        if not stem:
            return
        section_rules = rules.setdefault(stem.casefold(), {})
        previous = section_rules.get("_palette_kind")
        if previous is None:
            section_rules["_palette_kind"] = kind
        elif previous != kind:
            section_rules["_palette_kind"] = "ambiguous"

    def mark_resource_kind(
        value: str,
        kind: str,
        playback_kind: str | None = None,
    ) -> None:
        for stem in _palette_resource_stems({"image": value}):
            mark_asset_kind(stem, kind)
            if playback_kind is not None:
                mark_asset_playback_kind(stem, playback_kind)

    def mark_art_section_kind(
        section_name: str,
        kind: str,
        playback_kind: str | None = None,
    ) -> None:
        section_fields = art_fields_by_exact_name.get(section_name)
        if section_fields is None:
            return
        resource_stems = _palette_resource_stems(section_fields)
        if not resource_stems:
            resource_stems = (Path(section_name).stem.casefold(),)
        for stem in resource_stems:
            mark_asset_kind(stem, kind)
            if playback_kind is not None:
                mark_asset_playback_kind(stem, playback_kind)
        art_rules_for_section = art_rules.get(section_name.casefold())
        if art_rules_for_section is not None:
            previous = art_rules_for_section.get("_asset_kind")
            if previous is None:
                art_rules_for_section["_asset_kind"] = kind
            elif previous != kind:
                art_rules_for_section["_asset_kind"] = "ambiguous"
            if playback_kind is not None:
                previous_playback_kind = art_rules_for_section.get(
                    "_playback_kind"
                )
                if previous_playback_kind is None:
                    art_rules_for_section["_playback_kind"] = playback_kind
                elif previous_playback_kind != playback_kind:
                    art_rules_for_section["_playback_kind"] = "ambiguous"

    def mark_rules_reference_kind(
        value: str,
        kind: str,
        playback_kind: str | None = None,
    ) -> None:
        for name in reference_names(value):
            rules_section_name = find_rules_section(name)
            if rules_section_name is not None:
                art_section_name = rules_to_art.get(rules_section_name)
                if art_section_name is not None:
                    if playback_kind == "animation":
                        animation_art_sections.add(art_section_name)
                    mark_art_section_kind(
                        art_section_name,
                        kind,
                        playback_kind,
                    )
                else:
                    mark_resource_kind(name, kind, playback_kind)
            elif name in art_sections:
                art_section_name = name
                if playback_kind == "animation":
                    animation_art_sections.add(art_section_name)
                mark_art_section_kind(
                    art_section_name,
                    kind,
                    playback_kind,
                )
            else:
                mark_resource_kind(name, kind, playback_kind)

    for section, section_fields in rules_sections.items():
        section_id = section.casefold()
        for field, value in section_fields.items():
            normalized_field = field.casefold()
            if normalized_field == "projectile":
                projectile_names.update(reference_names(value))
            elif normalized_field in _ANIMATION_REFERENCE_FIELDS:
                mark_rules_reference_kind(
                    value,
                    "animation",
                    playback_kind="animation",
                )

        if section_id in {"overlaytypes", "terraintypes"}:
            for value in section_fields.values():
                mark_rules_reference_kind(value, "terrain")
        elif section_id == "particles":
            particle_names.update(
                name
                for value in section_fields.values()
                for name in reference_names(value)
            )
        elif section_id == "voxelanims":
            for value in section_fields.values():
                mark_rules_reference_kind(value, "unit")

        if section_id == "animations":
            for value in section_fields.values():
                resource_name = value.split(";", 1)[0].split(",", 1)[0].strip()
                mark_rules_reference_kind(
                    resource_name,
                    "animation",
                    playback_kind="animation",
                )

    in_animations_section = False
    for line in rules_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith((";", "#", "//")):
            continue
        if stripped.startswith("[") and "]" in stripped:
            section_name = stripped[1 : stripped.index("]")].strip()
            in_animations_section = (
                section_name.casefold() == "animations"
                and section_name not in duplicate_rules_sections
            )
            continue
        if not in_animations_section or "=" not in line:
            continue
        parts = line.split("=", 1)[1].strip().split(";")
        if len(parts) > 1 and parts[0].strip().casefold().startswith("old_"):
            mark_rules_reference_kind(
                parts[1].strip(),
                "animation",
                playback_kind="animation",
            )

    registry_kinds = {
        "buildingtypes": "building",
        "infantrytypes": "unit",
        "vehicletypes": "unit",
        "aircrafttypes": "unit",
    }
    for registry, kind in registry_kinds.items():
        for section, section_fields in rules_sections.items():
            if section.casefold() != registry:
                continue
            for rule_name in section_fields.values():
                rules_section_name = find_rules_section(rule_name.strip())
                art_section_name = rules_to_art.get(rules_section_name or "")
                if art_section_name is not None:
                    mark_art_section_kind(art_section_name, kind)

    for projectile_name in projectile_names:
        projectile_section_name = find_rules_section(projectile_name)
        if projectile_section_name is None:
            continue
        projectile_section = rules_sections[projectile_section_name]
        art_section_name = rules_to_art.get(projectile_section_name)
        if art_section_name is None:
            continue
        projectile_fields = {
            field.casefold(): value
            for field, value in projectile_section.items()
        }
        projectile_kind = (
            "unit"
            if _is_enabled(projectile_fields.get("firerspalette", ""))
            else "projectile"
        )
        mark_art_section_kind(art_section_name, projectile_kind)
    for particle_name in particle_names:
        particle_section_name = find_rules_section(particle_name)
        if (
            particle_section_name is None
            or particle_section_name in duplicate_rules_sections
            or "image" in duplicate_rules_keys.get(
                particle_section_name,
                (),
            )
        ):
            continue
        art_section_name = rules_to_art.get(particle_section_name or "")
        if art_section_name is not None:
            mark_art_section_kind(
                art_section_name,
                "animation",
                playback_kind="particle",
            )
        else:
            particle_section = rules_sections.get(particle_section_name)
            if particle_section is not None:
                image_name = particle_section.get("Image", "")
                mark_rules_reference_kind(
                    image_name,
                    "animation",
                    playback_kind="particle",
                )

    vehicle_rule_names = {
        name.casefold()
        for registry in ("vehicletypes", "aircrafttypes")
        for section_name, section_fields in rules_sections.items()
        if section_name.casefold() == registry
        for value in section_fields.values()
        for name in reference_names(value)
    }
    for rules_name, rules_fields in rules_sections.items():
        if (
            rules_name.casefold() not in vehicle_rule_names
            or rules_name in duplicate_rules_sections
        ):
            continue
        duplicate_keys = duplicate_rules_keys.get(rules_name, frozenset())
        if duplicate_keys.intersection(_UNIT_CONTEXT_ANIMATION_FIELDS):
            continue
        normalized_rules_fields = {
            field.casefold(): value for field, value in rules_fields.items()
        }
        art_name = rules_to_art.get(rules_name)
        art_fields = art_sections.get(art_name or "")
        normalized_art_fields = (
            {
                field.casefold(): value
                for field, value in art_fields.items()
            }
            if art_fields is not None
            else {}
        )
        if (
            art_name is None
            or art_fields is None
            or art_name in duplicate_art_sections
            or "remapable" in duplicate_art_keys.get(art_name, frozenset())
            or not _is_enabled(normalized_art_fields.get("remapable", ""))
        ):
            continue
        for field in _UNIT_CONTEXT_ANIMATION_FIELDS:
            value = normalized_rules_fields.get(field)
            if value is not None:
                for stem in _palette_resource_stems({"image": value}):
                    mark_asset_palette_kind(stem, "unit")
    for resource_stem, resource_rules in tuple(rules.items()):
        if resource_rules.get("_asset_kind") != "animation":
            continue
        # RA2/YR S and Y animation variants retain the base animation palette category.
        for faction_suffix in ("s", "y"):
            variant_stem = f"{resource_stem}{faction_suffix}"
            mark_asset_kind(variant_stem, "animation")
            playback_kind = resource_rules.get("_playback_kind")
            if playback_kind is not None:
                mark_asset_playback_kind(variant_stem, playback_kind)
    for stem, metadata in rules.items():
        if not any(
            metadata.get(field)
            for field in ("_asset_kind", "_playback_kind", "_palette_kind")
        ):
            continue
        art_section_rules = art_rules.setdefault(stem, {})
        for field in ("_asset_kind", "_playback_kind", "_palette_kind"):
            value = metadata.get(field)
            if value is None:
                continue
            previous = art_section_rules.get(field)
            if previous is None:
                art_section_rules[field] = value
            elif previous != value:
                art_section_rules[field] = "ambiguous"
    return (
        art_rules,
        {
            stem: tuple(conflicts)
            for stem, conflicts in timing_conflicts.items()
        },
        resolve_shp_frame_segments(
            rules_sections,
            art_sections,
            rules_to_art,
            projectile_names=frozenset(projectile_names),
            animation_art_sections=frozenset(animation_art_sections),
            duplicate_rules_sections=duplicate_rules_sections,
            duplicate_rules_keys=duplicate_rules_keys,
            duplicate_art_sections=duplicate_art_sections,
            duplicate_art_keys=duplicate_art_keys,
        ),
    )


def _game_mix_priority(path: Path) -> tuple[int, int]:
    name = path.name.casefold()
    expansion_match = re.fullmatch(r"expand(?:md)?([0-9]{2})\.mix", name)
    if expansion_match is not None:
        return 0, -int(expansion_match.group(1))
    if name in {"ra2.mix", "ra2md.mix"}:
        return 1, 0
    if name.startswith(("movie", "movmd", "theme", "lang")):
        return 3, 0
    return 2, 0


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
    elif rules.get("_palette_kind") == "unit":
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
    game_variant: str | None = None,
) -> tuple[str, ...]:
    asset_stem = Path(entry_name).stem.casefold()
    local_palettes = [palette for palette in palettes if palette.group == "local"]
    game_palettes = [
        palette for palette in palettes if palette.group in {"game", "other"}
    ]
    game_palettes = _prioritize_same_name_game_variant(
        game_palettes,
        game_variant,
    )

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
        if Path(name).stem.casefold().startswith(("mpls", "mpyls", "ldscrn"))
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

    related_local_palette = _best_shared_prefix_palette(
        asset_stem,
        local_palettes,
        minimum_prefix_length=_MIN_PALETTE_FAMILY_PREFIX_LENGTH,
    )
    if related_local_palette is not None:
        return (related_local_palette.name,)

    related_game_palette = _best_shared_prefix_palette(
        asset_stem,
        [palette for palette in game_palettes if palette.group == "game"],
    )
    if related_game_palette is not None:
        return (related_game_palette.name,)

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


def _game_variant_from_archive_context(context: tuple[str, ...]) -> str | None:
    archive_stems = tuple(
        Path(archive_name).stem.casefold()
        for part in context
        for archive_name in re.findall(r"[^!>\\/]+\.mix", part, re.IGNORECASE)
    )
    if any(stem.endswith("md") for stem in archive_stems):
        return "yr"
    if any(
        stem in {"ra2", "neutral", "expand", "ecache", "isogen", "isotem"}
        for stem in archive_stems
    ):
        return "ra2"
    return None


def _game_variant_from_palette_source(source: str) -> str | None:
    if not source.startswith("Game: "):
        return None
    return _game_variant_from_archive_context(tuple(source[6:].split("!")))


def _palette_matches_game_variant(palette: PaletteOption, game_variant: str) -> bool:
    if palette.group != "game":
        return True
    source_variant = _game_variant_from_palette_source(palette.source)
    return source_variant is None or source_variant == game_variant


def _prioritize_same_name_game_variant(
    palettes: Sequence[PaletteOption],
    game_variant: str | None,
) -> list[PaletteOption]:
    """Prefer the selected variant only among duplicate palette basenames."""
    ordered = list(palettes)
    if game_variant not in {"ra2", "yr"}:
        return ordered
    positions_by_name: dict[str, list[int]] = {}
    for index, palette in enumerate(ordered):
        positions_by_name.setdefault(
            Path(palette.name).name.casefold(),
            [],
        ).append(index)
    for positions in positions_by_name.values():
        if len(positions) < 2:
            continue
        candidates = [ordered[index] for index in positions]
        candidates.sort(
            key=lambda palette: (
                0 if _palette_matches_game_variant(palette, game_variant) else 1,
            )
        )
        for index, palette in zip(positions, candidates):
            ordered[index] = palette
    return ordered


def _best_shared_prefix_palette(
    asset_stem: str,
    palettes: list[PaletteOption],
    *,
    minimum_prefix_length: int = _MIN_PALETTE_FAMILY_PREFIX_LENGTH,
) -> PaletteOption | None:
    matching_palettes = []
    for palette in palettes:
        palette_stem = Path(palette.name).stem.casefold()
        shared_prefix_length = _common_prefix_length(asset_stem, palette_stem)
        if shared_prefix_length < minimum_prefix_length:
            continue
        matching_palettes.append((shared_prefix_length, palette))
    if not matching_palettes:
        return None

    longest_shared_prefix = max(
        prefix_length for prefix_length, _palette in matching_palettes
    )

    return min(
        (
            palette
            for prefix_length, palette in matching_palettes
            if prefix_length == longest_shared_prefix
        ),
        key=lambda palette: (
            palette.name.casefold(),
            palette.source.casefold(),
            palette.colors,
        ),
    )


def _common_prefix_length(first: str, second: str) -> int:
    length = 0
    for first_character, second_character in zip(first, second):
        if first_character != second_character:
            break
        length += 1
    return length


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
            loading_screen_palettes = _loading_screen_palette_names(
                entry_name,
                archive_stem=archive_stem,
            )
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


def _loading_screen_palette_names(
    entry_name: str,
    *,
    archive_stem: str = "load",
) -> tuple[str, ...]:
    match = re.fullmatch(r"ls\d{3}([a-z]+?)(\d*)", Path(entry_name).stem.casefold())
    if match is None:
        return ()
    name_family, sequence_number = match.groups()
    if not sequence_number:
        if archive_stem == "loadmd":
            family_stems = {
                "ukingdom": "mplsuk",
                "obs": "mplsobs",
                "yuri": "mpyls",
            }
            family_stem = family_stems.get(
                name_family,
                f"mpls{name_family[0]}",
            )
            return (f"{family_stem}.pal", "mpls.pal")
        if name_family == "obs":
            return ("mplsobs.pal",)
        return ("mpls.pal",)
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
