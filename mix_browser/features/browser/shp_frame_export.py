from __future__ import annotations

import os
import re
import shutil
import tempfile
import unicodedata
from concurrent.futures import CancelledError
from dataclasses import dataclass
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage, QImageWriter, QPainter

from mix_browser.features.browser.asset_preview import (
    DEFAULT_SHP_SHADOW_COLOR,
    EntryPreviewResult,
    ShpFrameSequence,
    indexed_frame_image,
    indexed_shp_frame_with_shadow_image,
    normalize_shp_shadow_color,
)
from mix_browser.features.browser.animation_timing import (
    ANIMATION_EXPORT_AUTO,
    ANIMATION_EXPORT_FIXED_DURATION,
    ANIMATION_EXPORT_FRAME_RATE,
    ANIMATION_EXPORT_RA2_YR,
    ANIMATION_LOOP_FOLLOW_SEGMENT,
    animation_frame_rates_durations_ms,
    effective_animation_frame_rate,
    animation_frame_durations_ms,
    animation_playback_rate,
    effective_frame_delay_playback_rate,
)
from mix_browser.features.browser.shp_sequences import (
    ShpFrameSegment,
    ShpFrameSegmentOpening,
    ShpFrameSegmentSelection,
    is_shp_shadow_frame,
    resolve_shp_animation_loop_indices,
    resolve_shp_frame_timing,
    shp_animation_sequence_indices,
    shp_frame_segment_timing_selections,
)
from mix_browser.features.browser.shp_game_cycle import (
    ShpGameCyclePlan,
    resolve_shp_game_cycle_plan,
)
from mix_browser.shared.application_errors import ApplicationApiError

SUPPORTED_SHP_FRAME_IMAGE_FORMATS = (
    "png",
    "bmp",
    "jpg",
    "jpeg",
    "jfif",
    "webp",
    "gif",
    "tif",
    "tiff",
)

SHP_EXPORT_INTERNAL_SEGMENT_LOOP_ERROR = (
    "GIF and WebP can only repeat from the first frame. This SHP has an "
    "infinite segment loop that starts later. Choose Ignore segment loop "
    "rules or turn off Loop to export one pass."
)
TRANSPARENT_SHP_FRAME_IMAGE_FORMATS = frozenset(
    {"png", "webp", "gif", "tif", "tiff"}
)
MULTI_FRAME_SHP_FRAME_IMAGE_FORMATS = frozenset(
    {"webp", "gif", "tif", "tiff"}
)
DEFAULT_MINIMUM_FRAME_DIGITS = 4
MAX_MINIMUM_FRAME_DIGITS = 32
_FRAME_RANGE_TILDE_SYMBOLS = frozenset("~˜⁓∼〜～")


@dataclass(frozen=True)
class ShpFrameExportOptions:
    destination_directory: Path
    frame_start: int = 1
    frame_end: int | None = None
    excluded_frame_ranges: tuple[tuple[int, int], ...] = ()
    filename_prefix: str | None = None
    separator: str = "_"
    numbering: str = "minimum-four"
    image_format: str = "png"
    image_quality: int = 90
    animation_frame_duration_ms: int = 100
    png_compression: int = 75
    tiff_compression: int = 1
    gif_colors: int = 256
    create_subfolder: bool = True
    transparent_index: bool = True
    combine_shadow_frames: bool = False
    exclude_empty_frames: bool = False
    overwrite: bool = False
    animation_frame_rate: int | None = None
    animation_timing_mode: str = ANIMATION_EXPORT_AUTO
    animation_game_mode: str = "single-player"
    animation_speed_level: int = 5
    animation_custom_speed_fps: int = 60
    animation_sequence_selections: tuple[ShpFrameSegmentSelection, ...] = ()
    animation_sequence_mode: str = "forward"
    animation_loop_mode: str = ANIMATION_LOOP_FOLLOW_SEGMENT
    animation_loop_enabled: bool = True
    shadow_color: str = DEFAULT_SHP_SHADOW_COLOR
    minimum_frame_digits: int = DEFAULT_MINIMUM_FRAME_DIGITS


def parse_frame_exclusion_ranges(value: str) -> tuple[tuple[int, int], ...]:
    value = value.strip()
    if not value:
        return ()

    value = "".join(
        "-"
        if unicodedata.category(character) == "Pd"
        or character in _FRAME_RANGE_TILDE_SYMBOLS
        or character in {"−", "⁃"}
        else character
        for character in value
    )
    value = re.sub(r"(?<=[0-9])\s*-\s*(?=[0-9])", "-", value)
    ranges: list[tuple[int, int]] = []
    position = 0
    while position < len(value):
        while position < len(value):
            character = value[position]
            category = unicodedata.category(character)
            if character == "-" or not (
                character.isspace() or category[0] in {"P", "S"}
            ):
                break
            position += 1
        if position == len(value):
            break

        first_match = re.match(r"[0-9]+", value[position:])
        if first_match is None:
            raise ValueError(
                f"Invalid excluded frame range near: {value[position:]}"
            )
        first = first_match.group(0)
        position += len(first)
        last = first
        if position < len(value) and value[position] == "-":
            position += 1
            last_match = re.match(r"[0-9]+", value[position:])
            if last_match is None:
                raise ValueError(
                    f"Invalid excluded frame range near: {value[position:]}"
                )
            last = last_match.group(0)
            position += len(last)
        try:
            start = int(first)
            end = int(last)
        except ValueError as exc:
            raise ValueError(
                f"Invalid excluded frame range near: {value[position:]}"
            ) from exc
        if start <= 0 or end < start:
            raise ValueError(
                f"Invalid excluded frame range: {first}-{last}"
            )
        ranges.append((start, end))
        if position < len(value):
            character = value[position]
            category = unicodedata.category(character)
            if character == "-" or not (
                character.isspace() or category[0] in {"P", "S"}
            ):
                raise ValueError(
                    f"Invalid excluded frame range near: {value[position:]}"
                )

    if not ranges:
        raise ValueError(f"Invalid excluded frame range: {value}")
    return tuple(ranges)


def selected_shp_frame_numbers(
    frame_count: int,
    options: ShpFrameExportOptions,
) -> tuple[int, ...]:
    end_frame = frame_count if options.frame_end is None else options.frame_end
    if not 1 <= options.frame_start <= end_frame <= frame_count:
        raise ApplicationApiError(
            "invalid_input",
            f"Frame range must be within 1..{frame_count}, with the start no greater than the end.",
        )
    excluded: set[int] = set()
    for start, end in options.excluded_frame_ranges:
        if not 1 <= start <= end <= frame_count:
            raise ApplicationApiError(
                "invalid_input",
                f"Excluded frame ranges must be within 1..{frame_count}.",
            )
        excluded.update(range(start, end + 1))
    frame_numbers = tuple(
        frame_number
        for frame_number in range(options.frame_start, end_frame + 1)
        if frame_number not in excluded
    )
    if not frame_numbers:
        raise ApplicationApiError("invalid_input", "The selected frame range contains no frames to export.")
    return frame_numbers


# @arch mix-browser.shp-export-frame-emptiness utility | en: Identifies empty exported frames before decoding their image pixels | zh: 在解码图像像素前识别导出帧是否为空
def shp_export_frame_is_empty(
    result: EntryPreviewResult,
    frame_number: int,
    *,
    combine_shadow_frames: bool = False,
) -> bool:
    frame_count = shp_frame_count_for_export(
        result,
        combine_shadow_frames=combine_shadow_frames,
    )
    if not 1 <= frame_number <= frame_count:
        raise ApplicationApiError(
            "invalid_input",
            f"Frame number must be within 1..{frame_count}.",
        )

    def is_source_frame_empty(index: int) -> bool:
        if isinstance(result.frames, ShpFrameSequence):
            return result.frames.is_empty_frame(index)
        return bool(result.frames[index].is_empty)

    frame_index = frame_number - 1
    if not combine_shadow_frames:
        return is_source_frame_empty(frame_index)
    shadow_frame_index = frame_index + frame_count
    return is_source_frame_empty(frame_index) and is_source_frame_empty(
        shadow_frame_index
    )


def has_empty_shp_export_frames(
    result: EntryPreviewResult,
    *,
    combine_shadow_frames: bool = False,
) -> bool:
    frame_count = shp_frame_count_for_export(
        result,
        combine_shadow_frames=combine_shadow_frames,
    )
    return any(
        shp_export_frame_is_empty(
            result,
            frame_number,
            combine_shadow_frames=combine_shadow_frames,
        )
        for frame_number in range(1, frame_count + 1)
    )


# @arch mix-browser.shp-export-frame-selection utility | en: Applies range exclusions and empty-frame filtering to exported SHP frames | zh: 对导出 SHP 帧应用范围排除与空帧筛选
def selected_shp_frame_numbers_for_result(
    result: EntryPreviewResult,
    options: ShpFrameExportOptions,
) -> tuple[int, ...]:
    frame_count = shp_frame_count_for_export(
        result,
        combine_shadow_frames=options.combine_shadow_frames,
    )
    frame_numbers = selected_shp_frame_numbers(frame_count, options)
    if options.exclude_empty_frames:
        frame_numbers = tuple(
            frame_number
            for frame_number in frame_numbers
            if not shp_export_frame_is_empty(
                result,
                frame_number,
                combine_shadow_frames=options.combine_shadow_frames,
            )
        )
        if not frame_numbers:
            raise ApplicationApiError(
                "invalid_input",
                "The selected frame range contains no frames to export.",
            )
    return frame_numbers


# @arch mix-browser.shp-frame-export-rate utility | en: Resolves and validates finite GIF/WebP timing from export settings | zh: 根据导出设置换算并校验 GIF/WebP 的有限时序
def animation_export_frame_rate(
    result: EntryPreviewResult,
    options: ShpFrameExportOptions,
    image_format: str,
) -> Fraction | None:
    image_format = image_format.casefold()
    if image_format not in {"gif", "webp"}:
        return None

    mode = options.animation_timing_mode
    if mode == ANIMATION_EXPORT_AUTO:
        mode = (
            ANIMATION_EXPORT_FRAME_RATE
            if options.animation_frame_rate is not None
            else ANIMATION_EXPORT_FIXED_DURATION
        )
    if mode == ANIMATION_EXPORT_FIXED_DURATION:
        return None
    if mode == ANIMATION_EXPORT_FRAME_RATE:
        if options.animation_frame_rate is None:
            raise ApplicationApiError(
                "invalid_input",
                "A finite animation frame rate is required for frame-rate timing.",
            )
        frame_rate = Fraction(options.animation_frame_rate, 1)
    elif mode == ANIMATION_EXPORT_RA2_YR:
        try:
            base_rate = animation_playback_rate(
                options.animation_game_mode,
                options.animation_speed_level,
                options.animation_custom_speed_fps,
            )
            frame_rate = effective_animation_frame_rate(
                base_rate,
                result.animation_timing,
                options.animation_speed_level,
            )
        except ValueError as exc:
            raise ApplicationApiError("invalid_input", str(exc)) from exc
        if frame_rate is None:
            raise ApplicationApiError(
                "invalid_input",
                "This animation's Rate does not advance frames in RA2/YR timing mode. Choose a fixed duration or FPS instead.",
            )
    else:
        raise ApplicationApiError(
            "invalid_input",
            "Animation timing mode must be auto, fixed-duration, frame-rate, or ra2yr.",
        )

    maximum_frame_rate = 100 if image_format == "gif" else 1000
    if not Fraction(1, 10) <= frame_rate <= maximum_frame_rate:
        raise ApplicationApiError(
            "invalid_input",
            f"{image_format.upper()} timing precision supports 0.1..{maximum_frame_rate} FPS. Choose a slower profile, fixed duration, or a higher-precision format.",
        )
    return frame_rate


# @arch mix-browser.shp-frame-export-durations utility | en: Resolves GIF/WebP frame durations from export timing mode and selected infantry sequences | zh: 根据导出时序模式和选中的 infantry 序列解析 GIF/WebP 逐帧时长
def animation_export_frame_durations_ms(
    result: EntryPreviewResult,
    frame_numbers: tuple[int, ...],
    options: ShpFrameExportOptions,
    image_format: str,
) -> tuple[int, ...] | None:
    image_format = image_format.casefold()
    if image_format not in {"gif", "webp"}:
        return None
    if not frame_numbers:
        raise ApplicationApiError(
            "invalid_input",
            "At least one frame is required for animation timing.",
        )

    mode = options.animation_timing_mode
    if mode == ANIMATION_EXPORT_AUTO:
        mode = (
            ANIMATION_EXPORT_FRAME_RATE
            if options.animation_frame_rate is not None
            else ANIMATION_EXPORT_FIXED_DURATION
        )
    if mode == ANIMATION_EXPORT_FIXED_DURATION:
        return (options.animation_frame_duration_ms,) * len(frame_numbers)
    if mode == ANIMATION_EXPORT_FRAME_RATE:
        frame_rate = animation_export_frame_rate(
            result,
            options,
            image_format,
        )
        if frame_rate is None:
            return None
        return animation_frame_durations_ms(
            len(frame_numbers),
            frame_rate,
            quantum_ms=10 if image_format == "gif" else 1,
        )
    if mode != ANIMATION_EXPORT_RA2_YR:
        raise ApplicationApiError(
            "invalid_input",
            "Animation timing mode must be auto, fixed-duration, frame-rate, or ra2yr.",
        )

    try:
        base_rate = animation_playback_rate(
            options.animation_game_mode,
            options.animation_speed_level,
            options.animation_custom_speed_fps,
        )
    except ValueError as exc:
        raise ApplicationApiError("invalid_input", str(exc)) from exc
    cycle_plan = _shp_game_cycle_plan_for_export(
        result,
        frame_numbers,
        options,
        image_format,
    )
    if cycle_plan is not None:
        frame_rates = tuple(
            Fraction(base_rate, 1) / frame_delay
            for frame_delay in cycle_plan.frame_duration_ticks
        )
        maximum_frame_rate = 100 if image_format == "gif" else 1000
        if any(
            frame_rate > maximum_frame_rate
            for frame_rate in frame_rates
        ):
            raise ApplicationApiError(
                "invalid_input",
                f"{image_format.upper()} timing precision cannot represent the inferred game action cycle. Choose fixed duration or FPS timing for this export.",
            )
        quantum_ms = 10 if image_format == "gif" else 1
        try:
            durations_ms = animation_frame_rates_durations_ms(
                frame_rates,
                quantum_ms=quantum_ms,
            )
        except ValueError as exc:
            raise ApplicationApiError("invalid_input", str(exc)) from exc
        maximum_duration_ms = (
            655_350 if image_format == "gif" else 16_777_215
        )
        if any(
            duration_ms < quantum_ms
            or duration_ms > maximum_duration_ms
            for duration_ms in durations_ms
        ):
            raise ApplicationApiError(
                "invalid_input",
                f"{image_format.upper()} timing precision cannot represent the inferred game action cycle. Choose fixed duration or FPS timing for this export.",
            )
        return durations_ms

    selected_frame_timings: dict[
        int,
        list[tuple[int, ShpFrameSegment | ShpFrameSegmentOpening]],
    ] = {}
    half_frame_count = (
        len(result.frames) // 2
        if options.combine_shadow_frames
        and len(result.frames) >= 2
        and len(result.frames) % 2 == 0
        else 0
    )
    sequence_selections = shp_frame_segment_timing_selections(
        result.shp_frame_segments,
        options.animation_sequence_selections,
    )
    for selection in sequence_selections:
        source = selection.opening or selection.segment
        if (
            source.frame_delay_ticks is None
            and source.total_duration_ticks is None
            and not source.timing_kind
        ):
            continue
        source_frames = selection.frame_numbers(len(result.frames))
        output_frames = tuple(
            dict.fromkeys(
                source_frame_number - half_frame_count
                if half_frame_count and source_frame_number > half_frame_count
                else source_frame_number
                for source_frame_number in source_frames
            )
        )
        for frame_number in output_frames:
            frame_candidates = selected_frame_timings.setdefault(
                frame_number,
                [],
            )
            candidate = (len(set(source_frames)), source)
            if candidate not in frame_candidates:
                frame_candidates.append(candidate)

    fallback_rate = None

    def fallback_frame_rate() -> Fraction | None:
        nonlocal fallback_rate
        if fallback_rate is None:
            fallback_rate = effective_animation_frame_rate(
                base_rate,
                result.animation_timing,
                options.animation_speed_level,
            )
        return fallback_rate

    frame_rates: list[Fraction] = []
    maximum_frame_rate = 100 if image_format == "gif" else 1000
    for frame_number in frame_numbers:
        frame_timing = resolve_shp_frame_timing(
            selected_frame_timings.get(frame_number, ())
        )
        frame_rate = None
        if frame_timing.ambiguous:
            frame_rate = Fraction(base_rate, 1)
        elif frame_timing.timing is not None:
            frame_delay = frame_timing.frame_delay_ticks
            if frame_delay is None:
                frame_rate = Fraction(base_rate, 1)
            elif frame_delay == 0:
                frame_rate = Fraction(base_rate, 1)
            else:
                frame_rate = effective_frame_delay_playback_rate(
                    base_rate,
                    frame_delay,
                    frame_timing.frame_delay_normalized,
                    options.animation_speed_level,
                )
        if frame_rate is None:
            frame_rate = fallback_frame_rate()
        if frame_rate is None:
            raise ApplicationApiError(
                "invalid_input",
                "This animation's Rate does not advance frames in RA2/YR timing mode. Choose a fixed duration or FPS instead.",
            )
        if not Fraction(1, 10) <= frame_rate <= maximum_frame_rate:
            raise ApplicationApiError(
                "invalid_input",
                f"{image_format.upper()} timing precision supports 0.1..{maximum_frame_rate} FPS. Choose a slower profile, fixed duration, or a higher-precision format.",
            )
        frame_rates.append(frame_rate)

    try:
        return animation_frame_rates_durations_ms(
            tuple(frame_rates),
            quantum_ms=10 if image_format == "gif" else 1,
        )
    except ValueError as exc:
        raise ApplicationApiError("invalid_input", str(exc)) from exc


def _shp_game_cycle_plan_for_export(
    result: EntryPreviewResult,
    frame_numbers: tuple[int, ...],
    options: ShpFrameExportOptions,
    image_format: str,
) -> ShpGameCyclePlan | None:
    if (
        image_format.casefold() not in {"gif", "webp"}
        or options.animation_timing_mode != ANIMATION_EXPORT_RA2_YR
        or not result.is_shp
    ):
        return None
    half_frame_count = (
        len(result.frames) // 2
        if options.combine_shadow_frames
        and len(result.frames) >= 2
        and len(result.frames) % 2 == 0
        else 0
    )

    def output_frame_number(frame_number: int) -> int | None:
        if half_frame_count and frame_number > half_frame_count:
            return frame_number - half_frame_count
        return frame_number

    return resolve_shp_game_cycle_plan(
        result.shp_frame_segments,
        options.animation_sequence_selections,
        len(result.frames),
        options.animation_speed_level,
        frame_numbers,
        frame_mapper=output_frame_number,
    )


# @arch mix-browser.resolve-shp-export-animation-sequence utility | en: Resolves the encoded frame order and internal repeat point for animated SHP exports | zh: 解析 SHP 动画导出的帧顺序与内部循环起点
def resolve_shp_export_animation_sequence(
    result: EntryPreviewResult,
    selected_frame_numbers: tuple[int, ...],
    options: ShpFrameExportOptions,
    *,
    loop_mode: str | None = None,
) -> tuple[tuple[int, ...], tuple[int, ...], int | None]:
    """Return the base frames, their encoded order, and an infinite loop point."""
    image_format = options.image_format.casefold()
    frame_numbers = selected_frame_numbers
    if options.animation_timing_mode == ANIMATION_EXPORT_RA2_YR:
        cycle_plan = _shp_game_cycle_plan_for_export(
            result,
            selected_frame_numbers,
            options,
            image_format,
        )
        if cycle_plan is not None:
            frame_numbers = cycle_plan.frame_numbers

    identity = tuple(range(len(frame_numbers)))
    if image_format not in {"gif", "webp"}:
        return frame_numbers, identity, None

    selected_loop_mode = loop_mode or options.animation_loop_mode
    if selected_loop_mode != ANIMATION_LOOP_FOLLOW_SEGMENT:
        return (
            frame_numbers,
            shp_animation_sequence_indices(
                len(frame_numbers),
                options.animation_sequence_mode,
            ),
            None,
        )

    loop_sources = tuple(
        dict.fromkeys(
            selection.opening or selection.segment
            for selection in options.animation_sequence_selections
        )
    ) or result.shp_frame_segments
    half_frame_count = (
        len(result.frames) // 2
        if options.combine_shadow_frames
        and len(result.frames) >= 2
        and len(result.frames) % 2 == 0
        else 0
    )

    def output_frame_number(frame_number: int) -> int | None:
        if half_frame_count and frame_number > half_frame_count:
            return frame_number - half_frame_count
        return frame_number

    sequence_indices, repeat_start_index = resolve_shp_animation_loop_indices(
        loop_sources,
        frame_numbers,
        len(result.frames),
        frame_mapper=output_frame_number,
        sequence_mode=options.animation_sequence_mode,
    )
    return frame_numbers, sequence_indices, repeat_start_index


def shp_frame_count_for_export(
    result: EntryPreviewResult,
    *,
    combine_shadow_frames: bool = False,
) -> int:
    frame_count = len(result.frames)
    if not combine_shadow_frames:
        return frame_count
    if not result.is_shp or frame_count < 2 or frame_count % 2:
        raise ApplicationApiError(
            "invalid_input",
            "Shadow merging requires an SHP with an even number of frames.",
        )
    return frame_count // 2


# @arch mix-browser.shp-frame-output-paths utility | en: Builds validated destination paths for the selected SHP frames | zh: 为筛选后的 SHP 帧生成并校验输出路径
def shp_frame_output_paths(
    source_name: str,
    frame_numbers: tuple[int, ...],
    options: ShpFrameExportOptions,
) -> tuple[Path, ...]:
    if not frame_numbers:
        raise ApplicationApiError("invalid_input", "No SHP frames were selected.")

    image_format = options.image_format.casefold()
    multi_frame_output = image_format in MULTI_FRAME_SHP_FRAME_IMAGE_FORMATS
    if image_format not in SUPPORTED_SHP_FRAME_IMAGE_FORMATS:
        raise ApplicationApiError(
            "invalid_input",
            "Supported SHP export formats are PNG, BMP, JPEG, WebP, GIF, and TIFF.",
        )
    if normalize_shp_shadow_color(options.shadow_color) is None:
        raise ApplicationApiError(
            "invalid_input",
            "SHP shadow color must be a valid RGB color.",
        )
    if not 1 <= options.image_quality <= 100:
        raise ApplicationApiError(
            "invalid_input",
            "Image quality must be within 1..100.",
        )
    if not 1 <= options.minimum_frame_digits <= MAX_MINIMUM_FRAME_DIGITS:
        raise ApplicationApiError(
            "invalid_input",
            f"Minimum frame-number width must be within 1..{MAX_MINIMUM_FRAME_DIGITS} digits.",
        )
    if image_format in {"webp", "gif"}:
        if options.animation_timing_mode not in {
            ANIMATION_EXPORT_AUTO,
            ANIMATION_EXPORT_FIXED_DURATION,
            ANIMATION_EXPORT_FRAME_RATE,
            ANIMATION_EXPORT_RA2_YR,
        }:
            raise ApplicationApiError(
                "invalid_input",
                "Unsupported animation timing mode.",
            )
        timing_mode = options.animation_timing_mode
        if timing_mode == ANIMATION_EXPORT_AUTO:
            timing_mode = (
                ANIMATION_EXPORT_FRAME_RATE
                if options.animation_frame_rate is not None
                else ANIMATION_EXPORT_FIXED_DURATION
            )
        if timing_mode == ANIMATION_EXPORT_FRAME_RATE:
            if options.animation_frame_rate is None:
                raise ApplicationApiError(
                    "invalid_input",
                    "A finite animation frame rate is required for frame-rate timing.",
                )
            maximum_frame_rate = 100 if image_format == "gif" else 1000
            if not 1 <= options.animation_frame_rate <= maximum_frame_rate:
                raise ApplicationApiError(
                    "invalid_input",
                    f"{image_format.upper()} timing precision supports 1..{maximum_frame_rate} FPS.",
                )
        elif timing_mode == ANIMATION_EXPORT_RA2_YR:
            if options.animation_frame_rate is not None:
                raise ApplicationApiError(
                    "invalid_input",
                    "Do not set animation_frame_rate with RA2/YR timing mode.",
                )
            try:
                animation_playback_rate(
                    options.animation_game_mode,
                    options.animation_speed_level,
                    options.animation_custom_speed_fps,
                )
            except ValueError as exc:
                raise ApplicationApiError("invalid_input", str(exc)) from exc
        else:
            minimum_duration_ms = 10 if image_format == "gif" else 1
            duration_is_invalid = not (
                minimum_duration_ms
                <= options.animation_frame_duration_ms
                <= 10_000
            ) or (
                image_format == "gif"
                and options.animation_frame_duration_ms % 10 != 0
            )
            if duration_is_invalid:
                duration_range = (
                    "10..10000 ms in 10 ms increments"
                    if image_format == "gif"
                    else "1..10000 ms"
                )
                raise ApplicationApiError(
                    "invalid_input",
                    f"{image_format.upper()} frame duration must be within {duration_range}.",
                )
    elif (
        options.animation_frame_rate is not None
        or options.animation_timing_mode
        not in {ANIMATION_EXPORT_AUTO, ANIMATION_EXPORT_FIXED_DURATION}
    ):
        raise ApplicationApiError(
            "invalid_input",
            "Animation timing options apply only to GIF and WebP output.",
        )
    if not 0 <= options.png_compression <= 100:
        raise ApplicationApiError(
            "invalid_input",
            "PNG compression must be within 0..100.",
        )
    if options.tiff_compression not in {0, 1, 2}:
        raise ApplicationApiError(
            "invalid_input",
            "TIFF compression must be one of 0, 1, or 2.",
        )
    if not 2 <= options.gif_colors <= 256:
        raise ApplicationApiError(
            "invalid_input",
            "GIF colors must be within 2..256.",
        )
    if (
        not multi_frame_output
        and options.numbering not in {"minimum-four", "fit"}
    ):
        raise ApplicationApiError(
            "invalid_input",
            "Unsupported frame-number padding mode.",
        )

    prefix = options.filename_prefix
    if prefix is None:
        prefix = Path(source_name.replace("\\", "/")).stem or "frame"
    _validate_filename_part(prefix, "filename prefix", allow_empty=False)
    if not multi_frame_output:
        _validate_filename_part(
            options.separator,
            "frame-number separator",
            allow_empty=True,
        )

    source_stem = Path(source_name.replace("\\", "/")).stem or "SHP"
    subfolder_name = (
        re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source_stem).strip(" .")
        or "SHP"
    )
    if subfolder_name.upper() in {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{number}" for number in range(1, 10)),
        *(f"LPT{number}" for number in range(1, 10)),
    }:
        subfolder_name += "_"
    destination_directory = options.destination_directory.expanduser()
    if options.create_subfolder:
        destination_directory /= subfolder_name

    extension = "." + image_format
    if multi_frame_output:
        return (destination_directory / f"{prefix}{extension}",)

    digits = len(str(max(frame_numbers)))
    if options.numbering == "minimum-four":
        digits = max(options.minimum_frame_digits, digits)
    return tuple(
        destination_directory
        / f"{prefix}{options.separator}{frame_number:0{digits}d}{extension}"
        for frame_number in frame_numbers
    )


# @arch mix-browser.shp-frame-export service | en: Exports selected indexed SHP frames as separate images, animations, or multi-page files | zh: 将所选索引色 SHP 帧导出为独立图片、动画或多页文件
def export_indexed_shp_frames(
    result: EntryPreviewResult,
    source_name: str,
    palette_index: int | None,
    options: ShpFrameExportOptions,
    *,
    progress: Callable[[int, int], None] | None = None,
    cancellation_requested: Callable[[], bool] | None = None,
) -> dict[str, object]:
    if not result.is_shp or not result.frames:
        raise ApplicationApiError(
            "unsupported_format",
            "The selected preview is not a supported SHP sprite.",
        )
    if not result.palettes:
        raise ApplicationApiError(
            "palette_unavailable",
            "No palette is available for the selected SHP sprite.",
        )

    selected_palette_index = (
        result.default_palette_index if palette_index is None else palette_index
    )
    if not 0 <= selected_palette_index < len(result.palettes):
        raise ApplicationApiError(
            "invalid_input",
            "The selected palette index is out of range.",
        )

    selected_frame_numbers = selected_shp_frame_numbers_for_result(
        result,
        options,
    )
    image_format = options.image_format.casefold()
    frame_numbers, sequence_indices, repeat_start_index = (
        resolve_shp_export_animation_sequence(
            result,
            selected_frame_numbers,
            options,
        )
    )
    if (
        image_format in {"gif", "webp"}
        and options.animation_loop_enabled
        and repeat_start_index is not None
        and repeat_start_index > 0
    ):
        raise ApplicationApiError(
            "invalid_input",
            SHP_EXPORT_INTERNAL_SEGMENT_LOOP_ERROR,
        )
    animation_durations_ms = animation_export_frame_durations_ms(
        result,
        selected_frame_numbers,
        options,
        image_format,
    )
    if image_format in {"gif", "webp"}:
        base_frame_count = len(frame_numbers)
        frame_numbers = tuple(frame_numbers[index] for index in sequence_indices)
        if animation_durations_ms is not None:
            if len(animation_durations_ms) == base_frame_count:
                animation_durations_ms = tuple(
                    animation_durations_ms[index]
                    for index in sequence_indices
                )
            else:
                raise ApplicationApiError(
                    "invalid_input",
                    "The selected animation sequence could not be aligned with its frame timings.",
                )
    targets = shp_frame_output_paths(source_name, frame_numbers, options)
    destination_directory = targets[0].parent
    try:
        destination_directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ApplicationApiError(
            "io_error",
            f"Could not create the output directory: {exc}",
        ) from exc

    extension = "." + image_format
    if not options.overwrite:
        existing = [
            path for path in targets if path.exists() or path.is_symlink()
        ]
        if existing:
            sample = ", ".join(str(path) for path in existing[:5])
            extra_count = len(existing) - 5
            if extra_count > 0:
                sample += f" and {extra_count} more"
            raise ApplicationApiError(
                "output_exists",
                f"Output files already exist: {sample}",
            )
    non_file_targets = [
        path
        for path in targets
        if (path.exists() or path.is_symlink())
        and not (path.is_file() or path.is_symlink())
    ]
    if non_file_targets:
        raise ApplicationApiError(
            "output_exists",
            f"An output path is not a regular file: {non_file_targets[0]}",
        )

    palette = result.palettes[selected_palette_index]
    shadow_color = (
        normalize_shp_shadow_color(options.shadow_color)
        or DEFAULT_SHP_SHADOW_COLOR
    )
    total = len(frame_numbers)
    if progress is not None:
        progress(0, total)

    def render_frame(frame_number: int) -> QImage:
        try:
            frame = (
                result.frames.get_frame(
                    frame_number - 1,
                    cancellation_requested,
                )
                if isinstance(result.frames, ShpFrameSequence)
                else result.frames[frame_number - 1]
            )
        except CancelledError:
            raise
        except (OSError, ValueError) as exc:
            raise ApplicationApiError(
                "unsupported_format",
                f"Could not decode SHP frame {frame_number}: {exc}",
            ) from exc
        transparent_zero = (
            image_format in TRANSPARENT_SHP_FRAME_IMAGE_FORMATS
            and options.transparent_index
        )
        if options.combine_shadow_frames:
            shadow_index = frame_count + frame_number - 1
            try:
                shadow = (
                    result.frames.get_frame(
                        shadow_index,
                        cancellation_requested,
                    )
                    if isinstance(result.frames, ShpFrameSequence)
                    else result.frames[shadow_index]
                )
            except CancelledError:
                raise
            except (OSError, ValueError) as exc:
                raise ApplicationApiError(
                    "unsupported_format",
                    f"Could not decode SHP shadow frame {shadow_index + 1}: {exc}",
                ) from exc
            image = indexed_shp_frame_with_shadow_image(
                frame,
                shadow,
                palette,
                transparent_zero=transparent_zero,
                shadow_color=shadow_color,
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
                frame,
                palette,
                transparent_zero=transparent_zero,
                shadow_mask=shadow_mask,
                shadow_color=shadow_color,
            )
        if image_format in {"bmp", "jpg", "jpeg", "jfif"}:
            image = _flatten_opaque_image(image, palette.colors[0])
        return image

    # Stage beside the outputs so the batch can roll back without crossing volumes.
    try:
        transaction_directory = Path(
            tempfile.mkdtemp(prefix=".shp-frame-export-", dir=destination_directory)
        )
    except OSError as exc:
        raise ApplicationApiError(
            "io_error",
            f"Could not prepare the SHP frame export: {exc}",
        ) from exc
    staged_directory = transaction_directory / "staged"
    backup_directory = transaction_directory / "backups"
    committed: list[tuple[Path, Path | None]] = []
    preserve_transaction_directory = False
    rollback_attempted = False

    def rollback_committed_outputs() -> list[str]:
        nonlocal rollback_attempted
        rollback_attempted = True
        errors = []
        for target, backup in reversed(committed):
            try:
                if backup is not None:
                    if not backup.exists() and not backup.is_symlink():
                        raise OSError(f"Backup is missing: {backup}")
                    os.replace(backup, target)
                elif target.exists() or target.is_symlink():
                    target.unlink()
            except OSError as exc:
                errors.append(f"{target}: {exc}")
        return errors

    def cancel_export() -> dict[str, object]:
        nonlocal preserve_transaction_directory
        rollback_errors = rollback_committed_outputs()
        if rollback_errors:
            preserve_transaction_directory = True
            raise ApplicationApiError(
                "io_error",
                "Export was cancelled, but some original files could not be restored. "
                f"Recovery files remain in {transaction_directory}: "
                + "; ".join(rollback_errors),
            )
        return {
            "cancelled": True,
            "frame_count": total,
            "completed_count": 0,
            "output_directory": str(destination_directory.resolve()),
            "output_paths": [],
        }

    def install_staged_output(staged_path: Path, target: Path, index: int) -> None:
        nonlocal preserve_transaction_directory
        backup_path: Path | None = None
        if target.exists() or target.is_symlink():
            if not options.overwrite:
                raise ApplicationApiError(
                    "output_exists",
                    f"The output file already exists: {target}",
                )
            if not (target.is_file() or target.is_symlink()):
                raise ApplicationApiError(
                    "output_exists",
                    f"An output path is not a regular file: {target}",
                )
            backup_path = backup_directory / f"{index:08d}.bak"
            os.replace(target, backup_path)
        try:
            os.replace(staged_path, target)
        except OSError as exc:
            if backup_path is not None:
                try:
                    os.replace(backup_path, target)
                except OSError as restore_error:
                    preserve_transaction_directory = True
                    raise ApplicationApiError(
                        "io_error",
                        "Could not replace an existing output file or restore it. "
                        f"The original is preserved at {backup_path}: {restore_error}",
                    ) from exc
            raise
        committed.append((target, backup_path))

    try:
        staged_directory.mkdir()
        backup_directory.mkdir()
        if image_format in MULTI_FRAME_SHP_FRAME_IMAGE_FORMATS:
            pillow_frames = []
            for completed, frame_number in enumerate(frame_numbers, start=1):
                if cancellation_requested is not None and cancellation_requested():
                    return cancel_export()
                pillow_frames.append(_pillow_rgba_frame(render_frame(frame_number)))
                if progress is not None and completed < total:
                    progress(completed, total)
            if cancellation_requested is not None and cancellation_requested():
                return cancel_export()

            image_data = _encode_multi_frame_image(
                image_format,
                pillow_frames,
                palette.colors[0],
                options,
                animation_durations_ms,
            )
            staged_path = staged_directory / f"00000001{extension}"
            staged_path.write_bytes(image_data)
            if cancellation_requested is not None and cancellation_requested():
                return cancel_export()
            install_staged_output(staged_path, targets[0], 1)
            if progress is not None:
                progress(total, total)
        else:
            for completed, (frame_number, target) in enumerate(
                zip(frame_numbers, targets),
                start=1,
            ):
                if cancellation_requested is not None and cancellation_requested():
                    return cancel_export()

                image = render_frame(frame_number)
                buffer = QBuffer()
                if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
                    raise ApplicationApiError(
                        "io_error",
                        "The image output buffer could not be opened.",
                    )
                try:
                    encoder_format = (
                        "jpeg"
                        if image_format in {"jpg", "jpeg", "jfif"}
                        else image_format
                    )
                    writer = QImageWriter(
                        buffer,
                        encoder_format.upper().encode("ascii"),
                    )
                    if image_format in {"jpg", "jpeg", "jfif"}:
                        writer.setQuality(options.image_quality)
                    if image_format == "png":
                        writer.setCompression(options.png_compression)
                    if not writer.write(image):
                        raise ApplicationApiError(
                            "unsupported_format",
                            f"Qt could not encode {encoder_format.upper()} images.",
                        )
                    image_data = bytes(buffer.data())
                finally:
                    buffer.close()

                staged_path = staged_directory / f"{completed:08d}{extension}"
                staged_path.write_bytes(image_data)
                install_staged_output(staged_path, target, completed)

                if progress is not None:
                    progress(completed, total)

        if cancellation_requested is not None and cancellation_requested():
            return cancel_export()
        output_directory = str(destination_directory.resolve())
        output_paths = [str(target.resolve()) for target in targets]
    except Exception as exc:
        rollback_errors = (
            [] if rollback_attempted else rollback_committed_outputs()
        )
        if rollback_errors:
            preserve_transaction_directory = True
            raise ApplicationApiError(
                "io_error",
                f"Export failed and some original files could not be restored. "
                f"Recovery files remain in {transaction_directory}: "
                + "; ".join(rollback_errors),
            ) from exc
        if isinstance(exc, ApplicationApiError):
            raise
        if isinstance(exc, OSError):
            raise ApplicationApiError(
                "io_error",
                f"Could not write SHP frames: {exc}",
            ) from exc
        raise
    finally:
        if not preserve_transaction_directory:
            shutil.rmtree(transaction_directory, ignore_errors=True)

    return {
        "cancelled": False,
        "frame_count": total,
        "completed_count": total,
        "output_directory": output_directory,
        "output_paths": output_paths,
    }


# @arch mix-browser.shp-frame-pillow-adapter utility | en: Converts a Qt SHP image into Pillow RGBA data for multi-frame encoders | zh: 将 Qt SHP 图像转换为多帧编码器所需的 Pillow RGBA 数据
def _pillow_rgba_frame(image: QImage):
    try:
        from PIL import Image
    except ImportError as exc:
        raise ApplicationApiError(
            "unsupported_format",
            "GIF, animated WebP, and multi-page TIFF export require Pillow.",
        ) from exc

    png_buffer = QBuffer()
    if not png_buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        raise ApplicationApiError(
            "io_error",
            "The intermediate frame image buffer could not be opened.",
        )
    try:
        if not image.save(png_buffer, "PNG"):
            raise ApplicationApiError(
                "unsupported_format",
                "Qt could not prepare an image for multi-frame export.",
            )
        png_data = bytes(png_buffer.data())
    finally:
        png_buffer.close()

    with Image.open(BytesIO(png_data)) as source:
        return source.convert("RGBA")


# @arch mix-browser.shp-frame-multiformat-encoder utility | en: Encodes SHP frames as animated GIF/WebP or multi-page TIFF | zh: 将 SHP 帧编码为 GIF/WebP 动画或多页 TIFF
def _encode_multi_frame_image(
    image_format: str,
    frames: list[object],
    background_color: tuple[int, int, int],
    options: ShpFrameExportOptions,
    animation_durations_ms: tuple[int, ...] | None,
) -> bytes:
    try:
        from PIL import Image
    except ImportError as exc:
        raise ApplicationApiError(
            "unsupported_format",
            "GIF, animated WebP, and multi-page TIFF export require Pillow.",
        ) from exc

    if image_format in {"webp", "gif"}:
        canvas_size = (
            max(frame.width for frame in frames),
            max(frame.height for frame in frames),
        )
        transparent_canvas = options.transparent_index
        canvas_color = (
            (0, 0, 0, 0)
            if transparent_canvas
            else (*background_color, 255)
        )
        normalized_frames = []
        for frame in frames:
            if frame.size == canvas_size:
                normalized_frames.append(frame)
                continue
            canvas = Image.new("RGBA", canvas_size, canvas_color)
            offset = (
                (canvas_size[0] - frame.width) // 2,
                (canvas_size[1] - frame.height) // 2,
            )
            canvas.alpha_composite(frame, offset)
            normalized_frames.append(canvas)
        frames = normalized_frames

    output = BytesIO()
    if image_format == "gif":
        animation_durations = list(
            animation_durations_ms
            or (options.animation_frame_duration_ms,) * len(frames)
        )
        transparency_masks = [
            frame.getchannel("A").point(
                lambda value: 255 if value < 128 else 0
            )
            for frame in frames
        ]
        has_transparency = any(
            mask.getbbox() is not None for mask in transparency_masks
        )
        opaque_colors = min(
            options.gif_colors - int(has_transparency),
            256 - int(has_transparency),
        )
        indexed_frames = []
        for frame, transparent_mask in zip(frames, transparency_masks):
            indexed = frame.convert("RGB").quantize(
                colors=opaque_colors,
                method=Image.Quantize.MEDIANCUT,
            )
            if has_transparency:
                palette = indexed.getpalette() or []
                palette.extend([0] * (768 - len(palette)))
                indexed.putpalette(palette[:768])
                indexed.paste(255, mask=transparent_mask)
                indexed.info["transparency"] = 255
            indexed_frames.append(indexed)
        save_options: dict[str, object] = {
            "format": "GIF",
            "save_all": True,
            "append_images": indexed_frames[1:],
            "duration": animation_durations,
            "disposal": 2,
            "optimize": False,
        }
        if options.animation_loop_enabled:
            save_options["loop"] = 0
        if has_transparency:
            save_options["transparency"] = 255
        indexed_frames[0].save(output, **save_options)
    elif image_format == "webp":
        animation_durations = list(
            animation_durations_ms
            or (options.animation_frame_duration_ms,) * len(frames)
        )
        frames[0].save(
            output,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=animation_durations,
            loop=0 if options.animation_loop_enabled else 1,
            quality=options.image_quality,
            lossless=False,
        )
    else:
        save_options = {
            "format": "TIFF",
            "save_all": True,
            "append_images": frames[1:],
        }
        compression = {
            1: "tiff_lzw",
            2: "packbits",
        }.get(options.tiff_compression)
        if compression is not None:
            save_options["compression"] = compression
        frames[0].save(output, **save_options)
    return output.getvalue()


# @arch mix-browser.shp-frame-opaque-compositor utility | en: Flattens SHP frame transparency onto the palette background for opaque formats | zh: 将 SHP 帧透明度铺到调色板背景色以供不透明格式导出
def _flatten_opaque_image(
    image: QImage,
    background_color: tuple[int, int, int],
) -> QImage:
    flattened = QImage(image.size(), QImage.Format.Format_RGB32)
    flattened.fill(QColor(*background_color))
    painter = QPainter(flattened)
    painter.drawImage(0, 0, image)
    painter.end()
    return flattened


def _validate_filename_part(value: str, label: str, *, allow_empty: bool) -> None:
    if not value and allow_empty:
        return
    if not value or any(
        character in '<>:"/\\|?*' or ord(character) < 32
        for character in value
    ):
        raise ApplicationApiError(
            "invalid_input",
            f"The {label} contains characters that cannot be used in a filename.",
        )
