from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

ANIMATION_PLAYBACK_FIXED = "fixed"
ANIMATION_PLAYBACK_RA2_YR = "ra2yr"

# The playback mode controls segment LoopCount handling. A separate boolean
# controls whether the completed sequence repeats.
ANIMATION_LOOP_IGNORE_SEGMENT = "ignore-segment"
ANIMATION_LOOP_FOLLOW_SEGMENT = "follow-segment"
# Retained to migrate preferences saved by the former combined loop selector.
ANIMATION_LOOP_NONE = "none"
DEFAULT_ANIMATION_LOOP_MODE = ANIMATION_LOOP_FOLLOW_SEGMENT
DEFAULT_ANIMATION_LOOP_ENABLED = True
ANIMATION_LOOP_MODES = frozenset(
    {
        ANIMATION_LOOP_IGNORE_SEGMENT,
        ANIMATION_LOOP_FOLLOW_SEGMENT,
    }
)

ANIMATION_EXPORT_AUTO = "auto"
ANIMATION_EXPORT_FIXED_DURATION = "fixed-duration"
ANIMATION_EXPORT_FRAME_RATE = "frame-rate"
ANIMATION_EXPORT_RA2_YR = "ra2yr"

MAX_CUSTOM_ANIMATION_FPS = 2_147_483_647
DEFAULT_ANIMATION_FIXED_INTERVAL_MS = 100
MAX_ANIMATION_FIXED_INTERVAL_MS = 10_000
_ANIMATION_RATE_REFERENCE_TICKS = 900

RA2_YR_GAME_SPEED_FPS = {
    "single-player": {
        0: 10,
        1: 12,
        2: 15,
        3: 20,
        4: 30,
        5: 60,
        6: None,
    },
    "multiplayer": {
        0: 10,
        1: 12,
        2: 15,
        3: 20,
        4: 30,
        5: 45,
        6: 60,
    },
}
DEFAULT_ANIMATION_PLAYBACK_MODE = ANIMATION_PLAYBACK_RA2_YR
DEFAULT_ANIMATION_GAME_MODE = "single-player"
DEFAULT_ANIMATION_SPEED_LEVEL = 5
DEFAULT_ANIMATION_CUSTOM_SPEED_FPS = 60


# @arch mix-browser.normalize-animation-loop-mode utility | en: Normalizes the segment-loop playback mode independently of the repeat toggle | zh: 独立规范化分段循环播放模式与循环开关
def normalize_animation_loop_mode(
    mode: object,
) -> str:
    if isinstance(mode, str) and mode in ANIMATION_LOOP_MODES:
        return mode
    return DEFAULT_ANIMATION_LOOP_MODE

_NORMALIZED_RATE_TICKS = {
    1: (2, 2, 1, 1, 1, 1, 1),
    2: (3, 3, 3, 2, 2, 2, 1),
    3: (5, 4, 4, 3, 3, 2, 2),
    4: (7, 6, 5, 4, 4, 4, 3),
}
# Table columns are engine GameSpeed 0..6 (fastest to slowest). The UI playback
# levels run in the opposite direction. The table and >=5 formula follow the
# documented Normalized delay rules:
# https://modenc.renegadeprojects.com/Normalized
# https://phobos.readthedocs.io/en/latest/New-or-Enhanced-Logics.html#customizable-infantry-sequence-rates


# @arch mix-browser.shp-animation-timing-rules model | en: Stores animation rate flags resolved from game rules | zh: 保存从游戏规则解析的动画速率标记
@dataclass(frozen=True)
class AnimationTimingRules:
    rate: Fraction | None = None
    random_rate: bool = False
    normalized: bool = False
    random_rate_range: tuple[int, int] | None = None
    rate_invalid: bool = False
    normalized_invalid: bool = False

    @property
    def representative_rate(self) -> Fraction | None:
        if self.random_rate:
            if self.random_rate_range is None or self.normalized_invalid:
                return None
            lower, upper = self.random_rate_range
            return Fraction(lower + upper, 2)
        if self.rate_invalid or self.normalized_invalid:
            return None
        if self.rate is not None:
            return self.rate
        return Fraction(_ANIMATION_RATE_REFERENCE_TICKS, 1)


# @arch mix-browser.animation-rate-delay utility | en: Converts an animation Rate value to its integer frame delay in game ticks | zh: 将动画 Rate 值换算为整数游戏刻帧间隔
def animation_rate_delay_ticks(rate: Fraction | int) -> Fraction:
    animation_rate = Fraction(rate)
    if animation_rate < 0:
        raise ValueError("Animation rate must not be negative.")
    if animation_rate == 0:
        return Fraction(0, 1)
    # Art animation Rate is converted with int(900 / Rate) before Normalized.
    # https://modenc.renegadeprojects.com/Rate
    return Fraction(
        int(Fraction(_ANIMATION_RATE_REFERENCE_TICKS, 1) / animation_rate),
        1,
    )


# @arch mix-browser.parse-animation-timing-rules utility | en: Parses Rate, RandomRate, and Normalized values from game rules | zh: 解析游戏规则中的 Rate、RandomRate 与 Normalized 值
def parse_animation_timing_rules(
    rate: str | None,
    random_rate: str | None,
    normalized: str | None,
) -> AnimationTimingRules | None:
    values_present = any(
        value is not None
        for value in (rate, random_rate, normalized)
    )
    if not values_present:
        return None

    parsed_rate = None
    if rate is not None:
        try:
            parsed_rate = Fraction(rate.strip())
        except (ValueError, ZeroDivisionError):
            parsed_rate = None

    random_rate_value = (random_rate or "").strip()
    random_rate_parts = tuple(
        part.strip() for part in random_rate_value.split(",")
    )
    random_rate_range = None
    if len(random_rate_parts) == 2:
        try:
            random_rate_values = tuple(
                int(part, 10) for part in random_rate_parts
            )
            random_rate_enabled = any(value != 0 for value in random_rate_values)
            if random_rate_enabled and all(
                value > 0 for value in random_rate_values
            ):
                random_rate_range = (
                    min(random_rate_values),
                    max(random_rate_values),
                )
        except ValueError:
            random_rate_enabled = bool(random_rate_value)
    else:
        random_rate_enabled = bool(random_rate_value) and (
            random_rate_value.casefold() not in {"no", "false", "0"}
        )

    normalized_value = (normalized or "").strip().casefold()
    normalized_valid_values = {"yes", "true", "1", "no", "false", "0"}
    return AnimationTimingRules(
        rate=parsed_rate,
        random_rate=random_rate_enabled,
        normalized=normalized_value in {"yes", "true", "1"},
        random_rate_range=random_rate_range,
        rate_invalid=rate is not None and parsed_rate is None,
        normalized_invalid=(
            normalized is not None
            and normalized_value not in normalized_valid_values
        ),
    )


# @arch mix-browser.normalized-animation-rate utility | en: Converts normalized animation rates through the RA2/YR game-speed table | zh: 按 RA2/YR 游戏速度表换算归一化动画速率
def normalized_rate_ticks(
    rate: Fraction | int,
    speed_level: int,
) -> Fraction:
    if not 0 <= speed_level <= 6:
        raise ValueError("Game speed level must be within 0..6.")
    normalized_rate = Fraction(rate)
    if normalized_rate < 0:
        raise ValueError("Animation rate must not be negative.")
    if normalized_rate.denominator == 1:
        known_ticks = _NORMALIZED_RATE_TICKS.get(normalized_rate.numerator)
        if known_ticks is not None:
            internal_speed = 6 - speed_level
            return Fraction(known_ticks[internal_speed], 1)
    internal_speed = 6 - speed_level
    return normalized_rate * 8 / (internal_speed + 1)


# @arch mix-browser.frame-delay-playback-rate utility | en: Converts a per-frame game-tick delay and optional Normalized rule into playback FPS | zh: 将逐帧游戏刻延迟和可选的 Normalized 规则换算为播放帧率
def effective_frame_delay_playback_rate(
    base_frames_per_second: int,
    frame_delay_ticks: Fraction | int,
    normalized: bool,
    speed_level: int,
) -> Fraction | None:
    if base_frames_per_second < 1:
        raise ValueError("Frame rate must be positive.")
    delay = Fraction(frame_delay_ticks)
    if delay < 0:
        raise ValueError("Frame delay must not be negative.")
    if delay == 0:
        return None
    effective_delay = (
        normalized_rate_ticks(delay, speed_level)
        if normalized
        else delay
    )
    if effective_delay <= 0:
        return None
    return Fraction(base_frames_per_second, 1) / effective_delay


# @arch mix-browser.effective-animation-frame-rate utility | en: Applies documented AnimationType Rate and Normalized timing or falls back for unsupported negative rates | zh: 应用 AnimationType 的已知 Rate 与 Normalized 时序，或对不支持的负速率回退
def effective_animation_frame_rate(
    base_frames_per_second: int,
    timing_rules: AnimationTimingRules | None,
    speed_level: int,
) -> Fraction | None:
    if timing_rules is None:
        return Fraction(base_frames_per_second, 1)
    rate = timing_rules.representative_rate
    if rate is None:
        return Fraction(base_frames_per_second, 1)
    # ModEnc lists -1 as special but does not define its playback behavior.
    # Other negative values are invalid/undocumented and must not become 900.
    if rate < 0:
        return Fraction(base_frames_per_second, 1)
    if rate == 0:
        return None
    frame_delay_ticks = animation_rate_delay_ticks(rate)
    if frame_delay_ticks <= 0:
        return None
    return effective_frame_delay_playback_rate(
        base_frames_per_second,
        frame_delay_ticks,
        timing_rules.normalized,
        speed_level,
    )


# @arch mix-browser.effective-infantry-sequence-frame-rate utility | en: Converts an infantry sequence's game-tick dwell and Normalized flag into playback FPS | zh: 将 infantry 序列的游戏刻停留时长与 Normalized 标记换算为播放帧率
def effective_infantry_sequence_frame_rate(
    base_frames_per_second: int,
    sequence_rate: int,
    normalized: bool,
    speed_level: int,
) -> Fraction | None:
    if base_frames_per_second < 1:
        raise ValueError("Frame rate must be positive.")
    return effective_frame_delay_playback_rate(
        base_frames_per_second,
        sequence_rate,
        normalized,
        speed_level,
    )


def normalize_animation_playback_preferences(
    mode: str,
    game_mode: str,
    speed_level: int,
    custom_speed_fps: int = DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
) -> tuple[str, str, int, int]:
    if mode not in {ANIMATION_PLAYBACK_FIXED, ANIMATION_PLAYBACK_RA2_YR}:
        mode = DEFAULT_ANIMATION_PLAYBACK_MODE
    if game_mode not in RA2_YR_GAME_SPEED_FPS:
        game_mode = DEFAULT_ANIMATION_GAME_MODE
    default_level = 5 if game_mode == "single-player" else 6
    try:
        speed_level = int(speed_level)
    except (TypeError, ValueError):
        speed_level = default_level
    if speed_level not in RA2_YR_GAME_SPEED_FPS[game_mode]:
        speed_level = default_level
    try:
        custom_speed_fps = int(custom_speed_fps)
    except (TypeError, ValueError):
        custom_speed_fps = DEFAULT_ANIMATION_CUSTOM_SPEED_FPS
    if not 1 <= custom_speed_fps <= MAX_CUSTOM_ANIMATION_FPS:
        custom_speed_fps = DEFAULT_ANIMATION_CUSTOM_SPEED_FPS
    return mode, game_mode, speed_level, custom_speed_fps


# @arch mix-browser.animation-playback-rate utility | en: Resolves RA2/YR game speed profiles to a finite playback rate | zh: 将 RA2/YR 游戏速度档位换算为有限播放帧率
def animation_playback_rate(
    game_mode: str,
    speed_level: int,
    custom_speed_fps: int = DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
) -> int:
    if game_mode not in RA2_YR_GAME_SPEED_FPS:
        raise ValueError("Unsupported game mode.")
    if speed_level not in RA2_YR_GAME_SPEED_FPS[game_mode]:
        raise ValueError("Unsupported game speed level.")
    configured_rate = RA2_YR_GAME_SPEED_FPS[game_mode][speed_level]
    if configured_rate is not None:
        return configured_rate
    if not 1 <= custom_speed_fps <= MAX_CUSTOM_ANIMATION_FPS:
        raise ValueError(
            f"Custom game speed must be within 1..{MAX_CUSTOM_ANIMATION_FPS} FPS."
        )
    return custom_speed_fps


# @arch mix-browser.animation-frame-durations utility | en: Distributes frame timing across a quantized animation time base | zh: 按动画容器的时间精度分摊逐帧时长
def animation_frame_durations_ms(
    frame_count: int,
    frames_per_second: int | float | Fraction,
    *,
    quantum_ms: int = 1,
) -> tuple[int, ...]:
    if frame_count < 1:
        raise ValueError("Frame count must be positive.")
    try:
        frames_per_second = Fraction(str(frames_per_second))
    except (ValueError, ZeroDivisionError) as exc:
        raise ValueError("Frame rate must be positive.") from exc
    if frames_per_second <= 0:
        raise ValueError("Frame rate must be positive.")
    if quantum_ms < 1:
        raise ValueError("Time-base precision must be positive.")

    durations: list[int] = []
    previous_total_ms = 0
    for frame_index in range(1, frame_count + 1):
        elapsed_units_exact = Fraction(
            frame_index * 1000,
            1,
        ) / (frames_per_second * quantum_ms)
        elapsed_units = (
            2 * elapsed_units_exact.numerator + elapsed_units_exact.denominator
        ) // (2 * elapsed_units_exact.denominator)
        elapsed_ms = elapsed_units * quantum_ms
        durations.append(elapsed_ms - previous_total_ms)
        previous_total_ms = elapsed_ms
    return tuple(durations)


# @arch mix-browser.animation-frame-rates-durations utility | en: Quantizes a per-frame FPS sequence onto an animation format's time base | zh: 将逐帧 FPS 序列量化到动画格式的时间精度
def animation_frame_rates_durations_ms(
    frame_rates: tuple[int | float | Fraction, ...],
    *,
    quantum_ms: int = 1,
) -> tuple[int, ...]:
    if not frame_rates:
        raise ValueError("At least one frame rate is required.")
    if quantum_ms < 1:
        raise ValueError("Time-base precision must be positive.")

    durations: list[int] = []
    cumulative_exact_ms = Fraction(0, 1)
    previous_total_ms = 0
    for value in frame_rates:
        try:
            frame_rate = Fraction(str(value))
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError("Frame rate must be positive.") from exc
        if frame_rate <= 0:
            raise ValueError("Frame rate must be positive.")
        cumulative_exact_ms += Fraction(1000, 1) / frame_rate
        elapsed_units_exact = cumulative_exact_ms / quantum_ms
        elapsed_units = (
            2 * elapsed_units_exact.numerator + elapsed_units_exact.denominator
        ) // (2 * elapsed_units_exact.denominator)
        elapsed_ms = elapsed_units * quantum_ms
        durations.append(elapsed_ms - previous_total_ms)
        previous_total_ms = elapsed_ms
    return tuple(durations)
