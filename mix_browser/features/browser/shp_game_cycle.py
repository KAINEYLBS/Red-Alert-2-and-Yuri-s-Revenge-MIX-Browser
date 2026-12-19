from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from fractions import Fraction

from mix_browser.features.browser.animation_timing import normalized_rate_ticks
from mix_browser.features.browser.shp_sequences import (
    ShpFrameSegment,
    ShpFrameSegmentOpening,
    ShpFrameSegmentSelection,
)


_SegmentSource = ShpFrameSegment | ShpFrameSegmentOpening

_RESTING_SEQUENCES_BY_ACTION = {
    "fire": frozenset({"stand"}),
    "fireup": frozenset({"ready", "guard", "stand"}),
    "secondaryfire": frozenset({"ready", "guard", "stand"}),
    "fireprone": frozenset({"prone"}),
    "secondaryprone": frozenset({"prone"}),
    "deployedfire": frozenset({"deployed", "deployedidle"}),
    "firefly": frozenset({"hover"}),
    "wetattack": frozenset({"tread"}),
}
_RESTING_SEQUENCE_NAMES = frozenset().union(
    *_RESTING_SEQUENCES_BY_ACTION.values()
)


# @arch mix-browser.shp-game-cycle-plan model | en: Holds an ordered SHP action cycle or an explicitly warned SHP-order fallback | zh: 保存按朝向排列的 SHP 动作循环或带警告的 SHP 原始顺序回退计划
@dataclass(frozen=True)
class ShpGameCyclePlan:
    frame_numbers: tuple[int, ...]
    frame_duration_ticks: tuple[Fraction, ...]
    cadence_ticks: int
    weapon_section: str
    action_names: tuple[str, ...]
    resting_name: str
    action_uses_tick_fallback: bool = False
    fallback_to_container_order: bool = False
    warning_kind: str = ""
    excluded_facing_indices: tuple[int, ...] = ()


# @arch mix-browser.shp-game-cycle-preset model | en: Describes a valid action and resting-segment pairing with shared facings | zh: 描述一组朝向存在交集的动作与静止分段预设
@dataclass(frozen=True)
class ShpGameCyclePreset:
    identifier: str
    action: ShpFrameSegmentSelection
    resting: ShpFrameSegmentSelection
    facing_indices: tuple[int, ...]
    cadence_ticks: int
    weapon_section: str


def _selection_source(selection: ShpFrameSegmentSelection) -> _SegmentSource:
    return selection.opening or selection.segment


def _source_selections(
    segments: tuple[ShpFrameSegment, ...],
) -> tuple[ShpFrameSegmentSelection, ...]:
    return tuple(
        selection
        for segment in segments
        for selection in (
            ShpFrameSegmentSelection(segment),
            *(
                ShpFrameSegmentSelection(segment, opening=opening)
                for opening in segment.openings
            ),
        )
    )


def _frame_range_signature(
    source: _SegmentSource,
    total_frame_count: int,
    facing_indices: tuple[int, ...],
) -> tuple[tuple[int, int], ...]:
    ranges: list[tuple[int, int]] = []
    for facing in facing_indices:
        start = source.start_frame + facing * source.facing_frame_step
        end = (
            total_frame_count
            if source.frame_count < 0
            else min(total_frame_count, start + source.frame_count)
        )
        if 0 <= start < end:
            ranges.append((start, end))
    return tuple(ranges)


def _eligible_facings(
    selection: ShpFrameSegmentSelection,
    total_frame_count: int,
    facing_domain: tuple[int, ...],
) -> set[int]:
    source = _selection_source(selection)
    selected = (
        set(range(source.facing_count))
        if selection.facing_indices is None
        else set(selection.facing_indices)
    )
    def has_frames(facing: int) -> bool:
        start = source.start_frame + facing * source.facing_frame_step
        return (
            source.frame_count != 0
            and 0 <= start < total_frame_count
        )

    if source.facing_count == 1 and len(facing_domain) > 1:
        return (
            set(facing_domain)
            if 0 in selected and has_frames(0)
            else set()
        )
    return {
        facing
        for facing in facing_domain
        if facing < source.facing_count
        and facing in selected
        and has_frames(facing)
    }


# @arch mix-browser.shp-game-cycle-presets service | en: Finds Rules/Art-backed action and resting-state pairings that share at least one facing | zh: 查找 Rules/Art 支持且至少共享一个朝向的动作与等待状态搭配
def shp_game_cycle_presets(
    segments: tuple[ShpFrameSegment, ...],
    total_frame_count: int,
) -> tuple[ShpGameCyclePreset, ...]:
    sources = _source_selections(segments)
    actions = tuple(
        selection
        for selection in sources
        if (
            (source := _selection_source(selection)).cycle_interval_ticks
            is not None
            and source.cycle_interval_ticks > 0
            and bool(source.cycle_group)
            and (
                source.frame_delay_ticks is not None
                and source.frame_delay_ticks > 0
                or source.timing_kind == "techno-firing"
            )
        )
    )
    resting = tuple(
        selection
        for selection in sources
        if (
            (source := _selection_source(selection)).name.casefold()
            in _RESTING_SEQUENCE_NAMES
            and source.frame_count > 0
        )
    )
    presets: list[ShpGameCyclePreset] = []
    seen: set[tuple[object, ...]] = set()
    for action in actions:
        action_source = _selection_source(action)
        for rest in resting:
            rest_source = _selection_source(rest)
            compatible_resting_names = _RESTING_SEQUENCES_BY_ACTION.get(
                action_source.name.casefold(),
                frozenset(),
            )
            if rest_source.name.casefold() not in compatible_resting_names:
                continue
            facing_domain = tuple(
                range(max(action_source.facing_count, rest_source.facing_count))
            )
            action_facings = _eligible_facings(
                action,
                total_frame_count,
                facing_domain,
            )
            rest_facings = _eligible_facings(
                rest,
                total_frame_count,
                facing_domain,
            )
            common_facings = tuple(sorted(action_facings & rest_facings))
            if not common_facings:
                continue
            action_signature = _frame_range_signature(
                action_source,
                total_frame_count,
                common_facings,
            )
            resting_signature = _frame_range_signature(
                rest_source,
                total_frame_count,
                common_facings,
            )
            deduplication_key = (
                action_source.cycle_group.casefold(),
                action_source.cycle_interval_ticks,
                action_signature,
                resting_signature,
            )
            if deduplication_key in seen:
                continue
            seen.add(deduplication_key)
            identifier = repr(
                (
                    action_source.source_section.casefold(),
                    action_source.source_key.casefold(),
                    action_source.name.casefold(),
                    action_source.start_frame,
                    action_source.frame_count,
                    action_source.cycle_group.casefold(),
                    rest_source.source_section.casefold(),
                    rest_source.source_key.casefold(),
                    rest_source.name.casefold(),
                    rest_source.start_frame,
                    rest_source.frame_count,
                )
            )
            presets.append(
                ShpGameCyclePreset(
                    identifier,
                    action,
                    rest,
                    common_facings,
                    int(action_source.cycle_interval_ticks or 0),
                    action_source.cycle_group.split("::", 1)[0],
                )
            )
    return tuple(presets)


def _is_resting_source(source: _SegmentSource) -> bool:
    return (
        source.name.casefold()
        in _RESTING_SEQUENCE_NAMES
        and source.frame_count > 0
    )


def _is_action_source(source: _SegmentSource) -> bool:
    return (
        source.cycle_interval_ticks is not None
        and source.cycle_interval_ticks > 0
        and bool(source.cycle_group)
        and (
            source.frame_delay_ticks is not None
            and source.frame_delay_ticks > 0
            or source.timing_kind == "techno-firing"
        )
    )


def _fallback_plan(
    expected_frame_numbers: tuple[int, ...],
    warning_kind: str,
) -> ShpGameCyclePlan:
    return ShpGameCyclePlan(
        expected_frame_numbers,
        (Fraction(1, 1),) * len(expected_frame_numbers),
        0,
        "",
        (),
        "",
        fallback_to_container_order=True,
        warning_kind=warning_kind,
    )


# @arch mix-browser.resolve-shp-game-cycle-plan service | en: Builds facing-intersection action cycles and warns when selections require SHP-order fallback | zh: 按所选朝向交集构建动作循环，并在需要回退 SHP 顺序时提供警告状态
def resolve_shp_game_cycle_plan(
    segments: tuple[ShpFrameSegment, ...],
    selections: tuple[ShpFrameSegmentSelection, ...],
    total_frame_count: int,
    speed_level: int,
    expected_frame_numbers: tuple[int, ...],
    *,
    frame_mapper: Callable[[int], int | None] | None = None,
) -> ShpGameCyclePlan | None:
    if total_frame_count <= 0 or not expected_frame_numbers:
        return None
    if not 0 <= speed_level <= 6:
        return None

    if not selections:
        inferred = _source_selections(segments)
        has_static_or_cycle_timing = any(
            source.frame_delay_ticks == 0
            or source.cycle_interval_ticks is not None
            for source in map(_selection_source, inferred)
        )
        if not has_static_or_cycle_timing:
            return None
        selections = inferred
        fallback_warning = "no-pairing"
    else:
        fallback_warning = "incomplete"

    mapper = frame_mapper or (lambda frame_number: frame_number)
    selected_frames: set[int] = set()
    for selection in selections:
        for source_frame in selection.frame_numbers(total_frame_count):
            mapped = mapper(source_frame)
            if mapped is None:
                return (
                    _fallback_plan(expected_frame_numbers, fallback_warning)
                    if any(
                        source.cycle_interval_ticks is not None
                        or source.frame_delay_ticks == 0
                        for source in map(_selection_source, selections)
                    )
                    else None
                )
            selected_frames.add(mapped)
    expected_set = set(expected_frame_numbers)
    if selected_frames != expected_set:
        has_cycle_intent = bool(
            any(selection.playback_preset_ids for selection in selections)
            or any(
                source.cycle_interval_ticks is not None
                or source.frame_delay_ticks == 0
                for source in map(_selection_source, selections)
            )
        )
        return (
            _fallback_plan(expected_frame_numbers, fallback_warning)
            if has_cycle_intent
            else None
        )

    preset_ids = tuple(
        dict.fromkeys(
            preset_id
            for selection in selections
            for preset_id in selection.playback_preset_ids
        )
    )
    if preset_ids and any(
        not selection.playback_preset_ids for selection in selections
    ):
        return _fallback_plan(expected_frame_numbers, fallback_warning)
    groups = (
        tuple(
            tuple(
                selection
                for selection in selections
                if preset_id in selection.playback_preset_ids
            )
            for preset_id in preset_ids
        )
        if preset_ids
        else (selections,)
    )

    built_frames: list[int] = []
    built_durations: list[Fraction] = []
    action_names: list[str] = []
    resting_names: list[str] = []
    weapon_sections: list[str] = []
    cadence_values: list[int] = []
    excluded_facings: set[int] = set()
    used_tick_fallback = False
    attempted_cycle = bool(preset_ids) or any(
        source.frame_delay_ticks == 0
        or source.cycle_interval_ticks is not None
        for source in map(_selection_source, selections)
    )

    for group in groups:
        if not group:
            return _fallback_plan(expected_frame_numbers, fallback_warning)
        group_sources = tuple(
            (selection, _selection_source(selection))
            for selection in group
        )
        actions = tuple(
            (selection, source)
            for selection, source in group_sources
            if _is_action_source(source)
        )
        resting = tuple(
            (selection, source)
            for selection, source in group_sources
            if _is_resting_source(source)
        )
        attempted_cycle = attempted_cycle or bool(actions or resting)
        if (
            len(actions) + len(resting) != len(group_sources)
            or not actions
            or not resting
        ):
            return (
                _fallback_plan(expected_frame_numbers, fallback_warning)
                if attempted_cycle
                else None
            )

        if any(
            _selection_source(rest).name.casefold()
            not in _RESTING_SEQUENCES_BY_ACTION.get(
                _selection_source(action).name.casefold(),
                frozenset(),
            )
            for action, _action_source in actions
            for rest, _rest_source in resting
        ):
            return _fallback_plan(expected_frame_numbers, fallback_warning)

        cadence_values_for_group = {
            int(source.cycle_interval_ticks or 0)
            for _selection, source in actions
        }
        weapon_groups = {
            source.cycle_group.split("::", 1)[0].casefold()
            for _selection, source in actions
        }
        if len(cadence_values_for_group) != 1 or len(weapon_groups) != 1:
            return _fallback_plan(expected_frame_numbers, fallback_warning)
        cadence_ticks = next(iter(cadence_values_for_group))
        if cadence_ticks <= 0:
            return _fallback_plan(expected_frame_numbers, fallback_warning)

        max_facing_count = max(
            source.facing_count for _selection, source in group_sources
        )
        facing_domain = tuple(range(max_facing_count))
        available_sets = tuple(
            _eligible_facings(selection, total_frame_count, facing_domain)
            for selection, _source in group_sources
        )
        common_facings = (
            set.intersection(*available_sets) if available_sets else set()
        )
        selected_facings = set.union(*available_sets) if available_sets else set()
        excluded_facings.update(selected_facings - common_facings)
        if not common_facings:
            return _fallback_plan(expected_frame_numbers, "no-facing-overlap")

        resting_by_range: dict[
            tuple[tuple[int, ...], ...],
            tuple[ShpFrameSegmentSelection, _SegmentSource],
        ] = {}
        for selection, source in resting:
            range_signature = tuple(
                source.frame_numbers(
                    total_frame_count,
                    facing if source.facing_count > 1 else 0,
                )
                for facing in sorted(common_facings)
            )
            resting_by_range.setdefault(range_signature, (selection, source))
        if len(resting_by_range) != 1:
            return _fallback_plan(expected_frame_numbers, fallback_warning)

        group_frames: list[int] = []
        group_durations: list[Fraction] = []
        ordered_actions = sorted(
            actions,
            key=lambda entry: (
                entry[1].start_frame,
                entry[1].name.casefold(),
            ),
        )
        for facing in sorted(common_facings):
            action_frame_total = Fraction(0, 1)
            facing_action_frames: list[int] = []
            facing_action_durations: list[Fraction] = []
            for selection, source in ordered_actions:
                source_facing = facing if source.facing_count > 1 else 0
                frames = tuple(
                    mapped
                    for source_frame in source.frame_numbers(
                        total_frame_count,
                        source_facing,
                    )
                    if (mapped := mapper(source_frame)) is not None
                )
                if not frames:
                    return _fallback_plan(expected_frame_numbers, fallback_warning)
                delay = source.frame_delay_ticks
                if delay is None and source.timing_kind == "techno-firing":
                    delay = 1
                    used_tick_fallback = True
                if delay is None or delay <= 0:
                    return _fallback_plan(expected_frame_numbers, fallback_warning)
                effective_delay = (
                    normalized_rate_ticks(delay, speed_level)
                    if source.frame_delay_normalized
                    else Fraction(delay, 1)
                )
                if effective_delay <= 0:
                    return _fallback_plan(expected_frame_numbers, fallback_warning)
                facing_action_frames.extend(frames)
                facing_action_durations.extend((effective_delay,) * len(frames))
                action_frame_total += effective_delay * len(frames)
                action_names.append(source.name)

            resting_selection, resting_source = next(
                iter(resting_by_range.values())
            )
            resting_facing = (
                facing if resting_source.facing_count > 1 else 0
            )
            resting_frames = tuple(
                mapped
                for source_frame in resting_source.frame_numbers(
                    total_frame_count,
                    resting_facing,
                )
                if (mapped := mapper(source_frame)) is not None
            )
            if not resting_frames:
                return _fallback_plan(expected_frame_numbers, fallback_warning)
            if len(set((*facing_action_frames, *resting_frames))) != len(
                facing_action_frames
            ) + len(resting_frames):
                return _fallback_plan(expected_frame_numbers, fallback_warning)
            remaining_ticks = Fraction(cadence_ticks, 1) - action_frame_total
            if remaining_ticks <= 0:
                return _fallback_plan(expected_frame_numbers, fallback_warning)
            resting_delay = resting_source.frame_delay_ticks
            if resting_delay is not None and resting_delay < 0:
                return _fallback_plan(expected_frame_numbers, fallback_warning)
            if resting_delay is None or resting_delay == 0:
                if len(resting_frames) != 1:
                    return _fallback_plan(
                        expected_frame_numbers,
                        fallback_warning,
                    )
                scheduled_resting_frames = [resting_frames[0]]
                scheduled_resting_durations = [remaining_ticks]
            else:
                effective_resting_delay = (
                    normalized_rate_ticks(
                        resting_delay,
                        speed_level,
                    )
                    if resting_source.frame_delay_normalized
                    else Fraction(resting_delay, 1)
                )
                if effective_resting_delay <= 0:
                    return _fallback_plan(
                        expected_frame_numbers,
                        fallback_warning,
                    )
                scheduled_resting_frames = []
                scheduled_resting_durations = []
                resting_ticks = Fraction(0, 1)
                for resting_frame in resting_frames:
                    if resting_ticks >= remaining_ticks:
                        break
                    duration = min(
                        effective_resting_delay,
                        remaining_ticks - resting_ticks,
                    )
                    scheduled_resting_frames.append(resting_frame)
                    scheduled_resting_durations.append(duration)
                    resting_ticks += duration
                if not scheduled_resting_frames:
                    return _fallback_plan(
                        expected_frame_numbers,
                        fallback_warning,
                    )
                scheduled_resting_durations[-1] += (
                    remaining_ticks - resting_ticks
                )
            group_frames.extend(
                (*facing_action_frames, *scheduled_resting_frames)
            )
            group_durations.extend(
                (*facing_action_durations, *scheduled_resting_durations)
            )
            resting_names.append(resting_source.name)
        cadence_values.append(cadence_ticks)
        weapon_sections.append(
            next(iter(weapon_groups))
        )
        built_frames.extend(group_frames)
        built_durations.extend(group_durations)

    if not built_frames:
        return _fallback_plan(expected_frame_numbers, fallback_warning)
    return ShpGameCyclePlan(
        tuple(built_frames),
        tuple(built_durations),
        cadence_values[0] if len(set(cadence_values)) == 1 else 0,
        ", ".join(dict.fromkeys(weapon_sections)),
        tuple(dict.fromkeys(action_names)),
        ", ".join(dict.fromkeys(resting_names)),
        used_tick_fallback,
        excluded_facing_indices=tuple(sorted(excluded_facings)),
        warning_kind=("partial-facing-overlap" if excluded_facings else ""),
    )
