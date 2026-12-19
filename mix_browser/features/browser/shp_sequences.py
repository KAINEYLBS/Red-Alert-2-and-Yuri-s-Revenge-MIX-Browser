from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
import re
from typing import Iterable, Mapping

from mix_browser.features.browser.theater_variants import (
    new_theater_variant_stems,
)


# @arch mix-browser.identify-shp-shadow-frame utility | en: Identifies shadow frames in the second half of an even SHP frame set | zh: 识别偶数帧 SHP 序列后半部分中的阴影帧
def is_shp_shadow_frame(frame_count: int, frame_number: int) -> bool:
    return (
        frame_count >= 2
        and frame_count % 2 == 0
        and frame_count // 2 < frame_number <= frame_count
    )


# @arch mix-browser.shp-frame-segment-opening model | en: Marks an opening subrange nested under its owning playback segment and carries its timing rule | zh: 标记嵌套在所属播放分段下的开头子区间并保存其时序规则
@dataclass(frozen=True)
class ShpFrameSegmentOpening:
    name: str
    start_frame: int
    frame_count: int
    facing_frame_step: int = 0
    facing_count: int = 1
    source_section: str = ""
    source_key: str = ""
    frame_delay_ticks: int | None = None
    frame_delay_normalized: bool = False
    timing_kind: str = ""
    timing_source_section: str = ""
    timing_source_key: str = ""
    cycle_interval_ticks: int | None = None
    cycle_group: str = ""
    # Animation Art sections use 1 for a single pass, -1 for infinite
    # looping, and values greater than 1 for a finite repeat count.
    loop_count: int | None = None
    total_duration_ticks: Fraction | None = None
    exclude_shadow_frames: bool = False

    def frame_numbers(
        self,
        total_frame_count: int,
        facing_indices: tuple[int, ...] | int | None = None,
    ) -> tuple[int, ...]:
        return _expanded_frame_numbers(
            self.start_frame,
            self.frame_count,
            self.facing_frame_step,
            self.facing_count,
            total_frame_count,
            facing_indices,
            self.exclude_shadow_frames,
        )


# @arch mix-browser.shp-frame-segment model | en: Describes a named SHP frame range, nested opening markers, and optional playback timing | zh: 描述带名称的 SHP 帧区间、嵌套开头标记及可选播放时序
@dataclass(frozen=True)
class ShpFrameSegment:
    name: str
    start_frame: int
    frame_count: int
    facing_frame_step: int = 0
    facing_count: int = 1
    source_section: str = ""
    source_key: str = ""
    openings: tuple[ShpFrameSegmentOpening, ...] = ()
    frame_delay_ticks: int | None = None
    frame_delay_normalized: bool = False
    timing_kind: str = ""
    timing_source_section: str = ""
    timing_source_key: str = ""
    cycle_interval_ticks: int | None = None
    cycle_group: str = ""
    # None means that this segment did not come from an Art LoopCount rule.
    loop_count: int | None = None
    # Total duration for ranges such as BuildingType Buildup, in game ticks.
    # The per-frame interval is resolved after the actual SHP range is known.
    total_duration_ticks: Fraction | None = None
    exclude_shadow_frames: bool = False

    def frame_numbers(
        self,
        total_frame_count: int,
        facing_indices: tuple[int, ...] | int | None = None,
    ) -> tuple[int, ...]:
        return _expanded_frame_numbers(
            self.start_frame,
            self.frame_count,
            self.facing_frame_step,
            self.facing_count,
            total_frame_count,
            facing_indices,
            self.exclude_shadow_frames,
        )


def _expanded_frame_numbers(
    start_frame: int,
    frame_count: int,
    facing_frame_step: int,
    facing_count: int,
    total_frame_count: int,
    facing_indices: tuple[int, ...] | int | None,
    exclude_shadow_frames: bool,
) -> tuple[int, ...]:
    if total_frame_count <= 0 or facing_count <= 0:
        return ()
    output: list[int] = []
    seen: set[int] = set()
    if facing_indices is None:
        facings = range(facing_count)
    elif isinstance(facing_indices, int):
        facings = (facing_indices,)
    else:
        facings = facing_indices
    for facing in facings:
        if not 0 <= facing < facing_count:
            continue
        start = start_frame + facing * facing_frame_step
        if start >= total_frame_count:
            break
        end = (
            total_frame_count
            if frame_count < 0
            else min(total_frame_count, start + frame_count)
        )
        for zero_based in range(start, end):
            frame_number = zero_based + 1
            if (
                exclude_shadow_frames
                and is_shp_shadow_frame(total_frame_count, frame_number)
            ):
                continue
            if frame_number not in seen:
                output.append(frame_number)
                seen.add(frame_number)
    return tuple(output)


# @arch mix-browser.shp-frame-segment-selection model | en: Stores one segment's selected facing set for preview playback | zh: 保存预览播放中某个分段所选的朝向集合
@dataclass(frozen=True)
class ShpFrameSegmentSelection:
    segment: ShpFrameSegment
    facing_indices: tuple[int, ...] | None = None
    opening: ShpFrameSegmentOpening | None = None
    playback_preset_ids: tuple[str, ...] = ()

    def frame_numbers(self, total_frame_count: int) -> tuple[int, ...]:
        if self.opening is not None:
            return self.opening.frame_numbers(
                total_frame_count,
                self.facing_indices,
            )
        return self.segment.frame_numbers(total_frame_count, self.facing_indices)


# @arch mix-browser.shp-frame-timing-resolution model | en: Reports the selected frame timing source or an ambiguity between equally specific rules | zh: 返回选中的帧时序来源或报告同等具体规则之间的冲突
@dataclass(frozen=True)
class ShpFrameTimingResolution:
    timing: ShpFrameSegment | ShpFrameSegmentOpening | None = None
    ambiguous: bool = False
    frame_delay_ticks: Fraction | None = None
    frame_delay_normalized: bool = False


# @arch mix-browser.shp-animation-loop-sequence model | en: Holds an SHP-order playback sequence and an optional infinite-loop entry point | zh: 保存按 SHP 顺序生成的播放帧序列及可选的无限循环回跳位置
@dataclass(frozen=True)
class ShpAnimationLoopSequence:
    frame_numbers: tuple[int, ...]
    repeat_start_index: int | None = None


# @arch mix-browser.shp-animation-sequence-indices utility | en: Maps a selected frame order to the indices for forward, reverse, and ping-pong playback | zh: 将所选帧顺序映射为正向、反向和往返播放所需的索引
def shp_animation_sequence_indices(
    frame_count: int,
    mode: str,
) -> tuple[int, ...]:
    forward = tuple(range(frame_count))
    if mode == "reverse":
        return tuple(reversed(forward))
    if mode == "forward-reverse":
        return forward + tuple(reversed(forward))
    if mode == "reverse-forward":
        return tuple(reversed(forward)) + forward
    return forward


# @arch mix-browser.resolve-shp-animation-loop-indices utility | en: Applies SHP segment LoopCount rules while preserving source indices for aligned frame timing | zh: 应用 SHP 分段 LoopCount 规则并保留索引以对齐逐帧时长
def resolve_shp_animation_loop_indices(
    segments: tuple[ShpFrameSegment | ShpFrameSegmentOpening, ...],
    frame_numbers: tuple[int, ...],
    total_frame_count: int,
    *,
    frame_mapper=None,
    sequence_mode: str = "forward",
) -> tuple[tuple[int, ...], int | None]:
    """Apply Art LoopCount rules and order each loop unit independently."""
    mapper = frame_mapper or (lambda frame_number: frame_number)
    # Keep the source segment identity with each rule.  Adjacent segments may
    # share the same LoopCount but still represent separate playback ranges.
    position_rules: list[set[tuple[int, int]]] = [
        set() for _ in frame_numbers
    ]
    positions_by_frame: dict[int, list[int]] = {}
    for index, frame_number in enumerate(frame_numbers):
        positions_by_frame.setdefault(frame_number, []).append(index)

    for segment_index, segment in enumerate(segments):
        loop_count = segment.loop_count
        if loop_count is None or loop_count == 1:
            continue
        mapped_frames = {
            mapped
            for source_frame in segment.frame_numbers(total_frame_count)
            if (mapped := mapper(source_frame)) is not None
        }
        for frame_number in mapped_frames:
            for index in positions_by_frame.get(frame_number, ()):
                position_rules[index].add((segment_index, loop_count))

    if any(len(rules) > 1 for rules in position_rules):
        return shp_animation_sequence_indices(
            len(frame_numbers),
            sequence_mode,
        ), None

    output: list[int] = []
    index = 0
    repeat_start_index = None
    while index < len(frame_numbers):
        rules = position_rules[index]
        loop_count = next(iter(rules))[1] if rules else 1
        if loop_count < -1:
            return shp_animation_sequence_indices(
                len(frame_numbers),
                sequence_mode,
            ), None
        if loop_count == -1:
            end = index + 1
            while (
                end < len(frame_numbers)
                and position_rules[end] == rules
            ):
                end += 1
            repeat_start_index = len(output)
            unit = tuple(range(index, end))
            unit_order = shp_animation_sequence_indices(
                len(unit),
                sequence_mode,
            )
            output.extend(unit[offset] for offset in unit_order)
            break
        end = index + 1
        while (
            end < len(frame_numbers)
            and position_rules[end] == rules
        ):
            end += 1
        unit = tuple(range(index, end))
        unit_order = shp_animation_sequence_indices(
            len(unit),
            sequence_mode,
        )
        ordered_unit = tuple(unit[offset] for offset in unit_order)
        if loop_count > 1:
            for _ in range(loop_count):
                output.extend(ordered_unit)
            index = end
            continue
        output.extend(ordered_unit)
        index = end
    return tuple(output), repeat_start_index


def resolve_shp_animation_loop_sequence(
    segments: tuple[ShpFrameSegment | ShpFrameSegmentOpening, ...],
    frame_numbers: tuple[int, ...],
    total_frame_count: int,
    *,
    frame_mapper=None,
    sequence_mode: str = "forward",
) -> ShpAnimationLoopSequence:
    indices, repeat_start_index = resolve_shp_animation_loop_indices(
        segments,
        frame_numbers,
        total_frame_count,
        frame_mapper=frame_mapper,
        sequence_mode=sequence_mode,
    )
    return ShpAnimationLoopSequence(
        tuple(frame_numbers[index] for index in indices),
        repeat_start_index,
    )


# @arch mix-browser.resolve-shp-frame-timing utility | en: Selects the most specific shared timing for a frame or reports conflicting overlapping rules | zh: 为帧选择最具体且一致的时序，或报告重叠规则冲突
def resolve_shp_frame_timing(
    candidates: Iterable[
        tuple[int, ShpFrameSegment | ShpFrameSegmentOpening]
    ],
) -> ShpFrameTimingResolution:
    applicable = tuple(
        (frame_count, source)
        for frame_count, source in candidates
        if frame_count > 0
        and (
            source.frame_delay_ticks is not None
            or source.total_duration_ticks is not None
            or bool(source.timing_kind)
        )
    )
    if not applicable:
        return ShpFrameTimingResolution()
    most_specific_count = min(frame_count for frame_count, _source in applicable)
    most_specific = tuple(
        source
        for frame_count, source in applicable
        if frame_count == most_specific_count
    )
    if len(most_specific) == 1:
        source = most_specific[0]
        delay = (
            source.total_duration_ticks / most_specific_count
            if source.total_duration_ticks is not None
            else Fraction(source.frame_delay_ticks)
            if source.frame_delay_ticks is not None
            else None
        )
        return ShpFrameTimingResolution(
            source,
            frame_delay_ticks=delay,
            frame_delay_normalized=(
                source.frame_delay_normalized
                if source.total_duration_ticks is None
                else False
            ),
        )
    timing_signatures = {
        (
            source.frame_delay_ticks,
            source.frame_delay_normalized,
            source.total_duration_ticks,
        )
        for source in most_specific
    }
    if len(timing_signatures) != 1 or any(
        source.frame_delay_ticks is None
        and source.total_duration_ticks is None
        for source in most_specific
    ):
        return ShpFrameTimingResolution(ambiguous=True)
    source = most_specific[0]
    delay = (
        source.total_duration_ticks / most_specific_count
        if source.total_duration_ticks is not None
        else Fraction(source.frame_delay_ticks)
        if source.frame_delay_ticks is not None
        else None
    )
    return ShpFrameTimingResolution(
        source,
        frame_delay_ticks=delay,
        frame_delay_normalized=(
            source.frame_delay_normalized
            if source.total_duration_ticks is None
            else False
        ),
    )


# @arch mix-browser.shp-frame-segment-timing-selections utility | en: Expands the current segment choice or infers every segment and opening for per-frame timing | zh: 将当前分段选择展开为逐帧计时来源，未选择时使用全部分段和开头
def shp_frame_segment_timing_selections(
    segments: tuple[ShpFrameSegment, ...],
    selections: tuple[ShpFrameSegmentSelection, ...],
) -> tuple[ShpFrameSegmentSelection, ...]:
    if selections:
        return selections
    inferred: list[ShpFrameSegmentSelection] = []
    for segment in segments:
        inferred.append(ShpFrameSegmentSelection(segment))
        inferred.extend(
            ShpFrameSegmentSelection(segment, opening=opening)
            for opening in segment.openings
        )
    return tuple(inferred)


_MAX_FACINGS = 64
_MAX_SEQUENCE_FRAME_COUNT = 32768
_INFANTRY_SEQUENCE_REGISTRY = "infantrytypes"
_BUILDING_REGISTRY = "buildingtypes"
_VEHICLE_SEQUENCE_REGISTRIES = {"vehicletypes", "aircrafttypes"}
_AIRCRAFT_REGISTRY = "aircrafttypes"
_BUILDING_RANGE_KEYS = ("AnimActive", "AnimIdle", "AnimAux1", "AnimAux2")
_BUILDING_RANGE_KEY_IDENTITIES = frozenset(
    key.casefold() for key in _BUILDING_RANGE_KEYS
)
_PROJECTILE_RANGE_KEYS = frozenset({"animlow", "animhigh"})
_ANIMATION_RANGE_KEYS = frozenset(
    {"start", "end", "loopstart", "loopend", "loopcount"}
)
# Art-to-Art animation references documented by the reference project.
_ART_ANIMATION_REFERENCE_ROLES = {
    "activeanim": "Building active animation",
    "activeanimdamaged": "Damaged building active animation",
    "activeanimgarrisoned": "Occupied building active animation",
    "activeanimtwo": "Building active animation 2",
    "activeanimtwodamaged": "Damaged building active animation 2",
    "activeanimthree": "Building active animation 3",
    "activeanimthreedamaged": "Damaged building active animation 3",
    "activeanimfour": "Building active animation 4",
    "activeanimfourdamaged": "Damaged building active animation 4",
    "bounceanim": "Bounce animation",
    "deployinganimdamaged": "Damaged deploy animation",
    "expireanim": "Expire animation",
    "idleanim": "Idle animation",
    "idleanimdamaged": "Damaged idle animation",
    "lowpower": "Low-power animation",
    "lowpowerdamaged": "Damaged low-power animation",
    "next": "Next animation",
    "preproductionanimgarrisoned": "Garrisoned pre-production animation",
    "productionanim": "Production animation",
    "productionanimdamaged": "Damaged production animation",
    "roofdeployinganimdamaged": "Damaged roof deploy animation",
    "spawns": "Spawn animation",
    "specialanim": "Special animation",
    "specialanimdamaged": "Damaged special animation",
    "specialanimtwo": "Special animation 2",
    "specialanimtwodamaged": "Damaged special animation 2",
    "specialanimthree": "Special animation 3",
    "specialanimthreedamaged": "Damaged special animation 3",
    "specialanimfour": "Special animation 4",
    "specialanimfourdamaged": "Damaged special animation 4",
    "superanim": "Super animation",
    "superanimdamaged": "Damaged super animation",
    "superanimtwo": "Super animation 2",
    "superanimtwodamaged": "Damaged super animation 2",
    "superanimthree": "Super animation 3",
    "superanimthreedamaged": "Damaged super animation 3",
    "superanimfour": "Super animation 4",
    "superanimfourdamaged": "Damaged super animation 4",
    "superlowpower": "Super low-power animation",
    "superlowpowerdamaged": "Damaged super low-power animation",
    "trailer": "Trailer",
    "traileranim": "Trailer animation",
    "underdooranimdamaged": "Damaged under-door animation",
    "underroofdooranimdamaged": "Damaged under-roof door animation",
}
# ChargeAnim is an obsolete presence flag in RA2/YR (the cached game data uses
# `yes`); SpecialZOverlay has no confirmed active effect. Neither identifies
# an animation segment, so neither belongs in the key-to-segment role map.
# `Sequence` is resolved onto its owning infantry SHP by the sequence parser below.
_TIMING_INFANTRY_SEQUENCE = "infantry-sequence"
_TIMING_BUILDING_CHANNEL = "building-channel"
_TIMING_BUILDING_BUILDUP = "building-buildup-time"
_TIMING_TECHNO_WALK = "techno-walk"
_TIMING_TECHNO_IDLE = "techno-idle"
_TIMING_PROJECTILE = "projectile"
_TIMING_PARTICLE_STATE = "particle-state"
_AIRBORNE_INFANTRY_SEQUENCES = frozenset(
    {
        "airdeathfalling",
        "airdeathstart",
        "firefly",
        "fly",
        "hover",
        "paradrop",
        "tumble",
    }
)
_AIR_STATE_DEPENDENT_INFANTRY_SEQUENCES = frozenset({"airdeathfinish"})
_PRIMARY_FIRE_INFANTRY_SEQUENCES = frozenset(
    {"fireup", "fireprone", "firefly", "wetattack"}
)
_SECONDARY_FIRE_INFANTRY_SEQUENCES = frozenset(
    {"secondaryfire", "secondaryprone"}
)
# The shipped defaults are documented by Phobos from the vanilla hardcoded
# infantry sequence rates: https://phobos.readthedocs.io/en/latest/New-or-Enhanced-Logics.html#customizable-infantry-sequence-rates
_DEFAULT_INFANTRY_SEQUENCE_TIMINGS = {
    "ready": (0, False),
    "guard": (0, False),
    "prone": (6, False),
    "walk": (3, False),
    "fireup": (1, False),
    "down": (1, False),
    "crawl": (1, False),
    "up": (1, False),
    "fireprone": (1, False),
    "idle1": (3, True),
    "idle2": (3, True),
    "die1": (1, False),
    "die2": (1, False),
    "die3": (1, False),
    "die4": (1, False),
    "die5": (1, False),
    "tread": (3, False),
    "swim": (1, False),
    "wetidle1": (3, True),
    "wetidle2": (3, True),
    "wetdie1": (1, False),
    "wetdie2": (1, False),
    "wetattack": (1, False),
    "hover": (2, True),
    "fly": (1, False),
    "tumble": (1, False),
    "firefly": (1, False),
    "deploy": (1, False),
    "deployed": (1, False),
    "deployedfire": (1, False),
    "deployedidle": (1, False),
    "undeploy": (1, False),
    "cheer": (3, True),
    "paradrop": (1, False),
    "airdeathstart": (3, False),
    "airdeathfalling": (1, False),
    "airdeathfinish": (3, False),
    "panic": (4, False),
    "shovel": (6, False),
    "carry": (3, False),
    "secondaryfire": (1, False),
    "secondaryprone": (1, False),
}


# @arch mix-browser.resolve-shp-frame-segments service | en: Resolves named SHP frame segments through Rules and Art links | zh: 通过 Rules 与 Art 关联解析命名 SHP 帧分段
def resolve_shp_frame_segments(
    rules_sections: Mapping[str, Mapping[str, str]],
    art_sections: Mapping[str, Mapping[str, str]],
    rules_to_art: Mapping[str, str],
    *,
    projectile_names: frozenset[str] | None = None,
    animation_art_sections: frozenset[str] = frozenset(),
    duplicate_rules_sections: frozenset[str] = frozenset(),
    duplicate_rules_keys: Mapping[str, frozenset[str]] | None = None,
    duplicate_art_sections: frozenset[str] = frozenset(),
    duplicate_art_keys: Mapping[str, frozenset[str]] | None = None,
) -> dict[str, tuple[ShpFrameSegment, ...]]:
    duplicate_rules_keys = duplicate_rules_keys or {}
    duplicate_art_keys = duplicate_art_keys or {}
    normalized_projectile_names = (
        None
        if projectile_names is None
        else frozenset(name.casefold() for name in projectile_names)
    )
    sequence_timing_defaults = _infantry_sequence_timing_defaults(
        rules_sections,
        duplicate_rules_sections,
        duplicate_rules_keys,
    )
    segments_by_asset: dict[str, list[ShpFrameSegment]] = {}
    unbounded_animation_candidates: dict[
        str,
        set[tuple[str, str]],
    ] = {}
    emitted: set[tuple[object, ...]] = set()
    direct_art_stems: set[str] = set()
    for art_name, art_fields in art_sections.items():
        duplicate_keys = duplicate_art_keys.get(art_name, frozenset())
        if art_name in duplicate_art_sections or "image" in duplicate_keys:
            direct_art_stems.add(Path(art_name).stem.casefold())
            continue
        direct_art_stems.update(_image_stems(art_name, art_fields))

    def add_segment(stem: str, segment: ShpFrameSegment) -> None:
        if not stem or segment.frame_count == 0:
            return
        identity = (
            stem,
            segment.name.casefold(),
            segment.start_frame,
            segment.frame_count,
            segment.facing_frame_step,
            segment.facing_count,
            segment.source_section.casefold(),
            segment.source_key.casefold(),
            segment.frame_delay_ticks,
            segment.frame_delay_normalized,
            segment.total_duration_ticks,
            segment.exclude_shadow_frames,
            segment.timing_kind,
            segment.timing_source_section.casefold(),
            segment.timing_source_key.casefold(),
            segment.cycle_interval_ticks,
            segment.cycle_group.casefold(),
            segment.loop_count,
        )
        if identity in emitted:
            return
        emitted.add(identity)
        segments_by_asset.setdefault(stem, []).append(segment)

    rules_by_art: dict[str, list[tuple[str, Mapping[str, str]]]] = {}
    for rules_name, art_name in rules_to_art.items():
        if (
            rules_name in duplicate_rules_sections
            or "image" in duplicate_rules_keys.get(rules_name, ())
            or art_name in duplicate_art_sections
        ):
            continue
        rules_fields = rules_sections.get(rules_name)
        art_fields = art_sections.get(art_name)
        if rules_fields is None or art_fields is None:
            continue
        rules_by_art.setdefault(art_name, []).append((rules_name, rules_fields))

    infantry_names = _registry_names(
        rules_sections,
        _INFANTRY_SEQUENCE_REGISTRY,
    )
    building_names = _registry_names(rules_sections, _BUILDING_REGISTRY)
    vehicle_names = set().union(
        *(
            _registry_names(rules_sections, registry)
            for registry in _VEHICLE_SEQUENCE_REGISTRIES
        )
    )
    aircraft_names = _registry_names(
        rules_sections,
        _AIRCRAFT_REGISTRY,
    )
    projectile_names = normalized_projectile_names or frozenset()
    particle_art_sections: set[str] = set()

    animation_roles_by_art: dict[str, set[str]] = {}
    for owner_name, owner_fields in art_sections.items():
        duplicate_keys = duplicate_art_keys.get(owner_name, frozenset())
        for key, value in owner_fields.items():
            role_name = _ART_ANIMATION_REFERENCE_ROLES.get(key.casefold())
            if role_name is None or key.casefold() in duplicate_keys:
                continue
            for raw_target in value.split(";", 1)[0].split(","):
                target_name = raw_target.strip().strip("\"'")
                if not target_name:
                    continue
                animation_roles_by_art.setdefault(
                    target_name,
                    set(),
                ).add(role_name)

    rules_sections_by_folded_name: dict[str, list[str]] = {}
    for rules_name in rules_sections:
        rules_sections_by_folded_name.setdefault(
            rules_name.casefold(),
            [],
        ).append(rules_name)

    def weapon_cycle(
        owner_fields: Mapping[str, str],
        weapon_key: str,
        owner_duplicate_keys: frozenset[str],
    ) -> tuple[int, str] | None:
        if weapon_key in owner_duplicate_keys:
            return None
        weapon_name = _casefolded_value(owner_fields, weapon_key)
        if weapon_name is None:
            return None
        weapon_name = weapon_name.split(";", 1)[0].strip().strip("\"'")
        if not weapon_name or weapon_name.casefold() in {"none", "null"}:
            return None
        if weapon_name not in rules_sections:
            matches = rules_sections_by_folded_name.get(
                weapon_name.casefold(),
                (),
            )
            if len(matches) != 1:
                return None
            weapon_name = matches[0]
        if weapon_name in duplicate_rules_sections:
            return None
        weapon_fields = rules_sections[weapon_name]
        weapon_duplicate_keys = duplicate_rules_keys.get(
            weapon_name,
            frozenset(),
        )
        if "rof" in weapon_duplicate_keys:
            return None
        raw_rof = _casefolded_value(weapon_fields, "rof")
        rof = _single_integer(raw_rof) if raw_rof is not None else None
        if rof is None or rof <= 0:
            return None
        return rof, weapon_name

    def infantry_cycle_specs(
        rules_fields: Mapping[str, str],
        duplicate_keys: frozenset[str],
    ) -> tuple[
        tuple[int, str] | None,
        tuple[int, str] | None,
        tuple[int, str] | None,
    ]:
        primary = weapon_cycle(rules_fields, "primary", duplicate_keys)
        secondary = weapon_cycle(
            rules_fields,
            "secondary",
            duplicate_keys,
        )
        deployed = None
        deploy_fire_enabled = False
        for key in ("deployfire", "issimpledeployer"):
            raw_enabled = _casefolded_value(rules_fields, key)
            if (
                key not in duplicate_keys
                and raw_enabled is not None
                and raw_enabled.split(";", 1)[0].strip().casefold()
                in {"yes", "true", "1"}
            ):
                deploy_fire_enabled = True
                break
        if deploy_fire_enabled and "deployfireweapon" not in duplicate_keys:
            raw_weapon_index = _casefolded_value(
                rules_fields,
                "deployfireweapon",
            )
            weapon_index = (
                _single_integer(raw_weapon_index)
                if raw_weapon_index is not None
                else 1
            )
            if weapon_index is not None and weapon_index >= 0:
                weapon_key = (
                    "primary"
                    if weapon_index == 0
                    else "secondary"
                    if weapon_index == 1
                    else f"weapon{weapon_index + 1}"
                )
                deployed = weapon_cycle(
                    rules_fields,
                    weapon_key,
                    duplicate_keys,
                )
        return primary, secondary, deployed

    def generic_firing_cycle(
        rules_fields: Mapping[str, str],
        duplicate_keys: frozenset[str],
    ) -> tuple[int, str] | None:
        if "primary" in duplicate_keys or "secondary" in duplicate_keys:
            return None
        configured_weapons = tuple(
            key
            for key in ("primary", "secondary")
            if _casefolded_value(rules_fields, key)
            and _casefolded_value(rules_fields, key).strip().casefold()
            not in {"none", "null"}
        )
        cycles = tuple(
            weapon_cycle(rules_fields, key, duplicate_keys)
            for key in configured_weapons
        )
        if not configured_weapons or any(cycle is None for cycle in cycles):
            return None
        unique_cycles = set(cycles)
        return next(iter(unique_cycles)) if len(unique_cycles) == 1 else None

    particle_system_behaviors: dict[str, list[str | None]] = {}
    for system_name, system_fields in rules_sections.items():
        if "holdswhat" in duplicate_rules_keys.get(
            system_name,
            frozenset(),
        ):
            continue
        holds_what = _casefolded_value(system_fields, "holdswhat")
        if holds_what is None:
            continue
        behaves_like = (
            None
            if "behaveslike" in duplicate_rules_keys.get(
                system_name,
                frozenset(),
            )
            else _casefolded_value(system_fields, "behaveslike")
        )
        behavior = (
            behaves_like.split(";", 1)[0].strip().casefold()
            if behaves_like is not None
            else None
        )
        for raw_particle_name in holds_what.split(","):
            particle_name = (
                raw_particle_name.split(";", 1)[0].strip().strip("\"'")
            )
            if not particle_name:
                continue
            if particle_name in rules_sections:
                particle_section_name = particle_name
            else:
                matches = rules_sections_by_folded_name.get(
                    particle_name.casefold(),
                    (),
                )
                particle_section_name = matches[0] if len(matches) == 1 else None
            if particle_section_name is not None:
                particle_system_behaviors.setdefault(
                    particle_section_name.casefold(),
                    [],
                ).append(behavior)

    particle_registry_sections = tuple(
        section
        for section in rules_sections
        if section.casefold() == "particles"
    )
    if (
        len(particle_registry_sections) == 1
        and particle_registry_sections[0] not in duplicate_rules_sections
    ):
        particle_registry = particle_registry_sections[0]
        for raw_particle_name in rules_sections[particle_registry].values():
            particle_name = (
                raw_particle_name.split(";", 1)[0].strip().strip("\"'")
            )
            if not particle_name:
                continue
            if particle_name in rules_sections:
                particle_section_name = particle_name
            else:
                candidates = rules_sections_by_folded_name.get(
                    particle_name.casefold(),
                    (),
                )
                particle_section_name = (
                    candidates[0] if len(candidates) == 1 else None
                )
            if (
                particle_section_name is None
                or particle_section_name in duplicate_rules_sections
            ):
                continue
            particle_art_name = rules_to_art.get(particle_section_name)
            particle_rules = rules_sections[particle_section_name]
            if particle_art_name is not None:
                if (
                    particle_art_name in duplicate_art_sections
                    or "image" in duplicate_art_keys.get(
                        particle_art_name,
                        frozenset(),
                    )
                ):
                    continue
                particle_art = art_sections.get(particle_art_name)
                if particle_art is None:
                    continue
                particle_art_sections.add(particle_art_name)
                particle_stems = _image_stems(
                    particle_art_name,
                    particle_art,
                )
            else:
                if "image" in duplicate_rules_keys.get(
                    particle_section_name,
                    frozenset(),
                ):
                    continue
                particle_stems = _image_stems(
                    particle_section_name,
                    particle_rules,
                )
            _add_particle_range(
                particle_stems,
                particle_section_name,
                particle_rules,
                duplicate_rules_keys.get(
                    particle_section_name,
                    frozenset(),
                ),
                tuple(
                    particle_system_behaviors.get(
                        particle_section_name.casefold(),
                        (),
                    )
                ),
                add_segment,
            )

    for art_name, art_fields in art_sections.items():
        if art_name in duplicate_art_sections:
            continue
        if "image" in duplicate_art_keys.get(art_name, ()):
            continue
        asset_stems = _image_stems(art_name, art_fields)
        normalized_art = {
            field.casefold(): value for field, value in art_fields.items()
        }
        linked_rules = rules_by_art.get(art_name, ())
        linked_building_rules = [
            (rules_name, rules_fields)
            for rules_name, rules_fields in linked_rules
            if rules_name in building_names
        ]
        linked_vehicle_rules = [
            (rules_name, rules_fields)
            for rules_name, rules_fields in linked_rules
            if rules_name in vehicle_names
        ]
        linked_projectile_rules = [
            (rules_name, rules_fields)
            for rules_name, rules_fields in linked_rules
            if rules_name.casefold() in projectile_names
        ]

        if (
            art_name not in particle_art_sections
            or art_name in animation_art_sections
        ):
            referenced_roles = animation_roles_by_art.get(
                art_name,
                set(),
            )
            if referenced_roles:
                for role_name in sorted(referenced_roles):
                    _add_animation_ranges(
                        asset_stems,
                        art_name,
                        normalized_art,
                        duplicate_art_keys.get(art_name, frozenset()),
                        role_name,
                        add_segment,
                    )
            else:
                _add_animation_ranges(
                    asset_stems,
                    art_name,
                    normalized_art,
                    duplicate_art_keys.get(art_name, frozenset()),
                    None,
                    add_segment,
                )
            if (
                referenced_roles
                and not _ANIMATION_RANGE_KEYS.intersection(
                    duplicate_art_keys.get(art_name, frozenset())
                )
                and not _ANIMATION_RANGE_KEYS.intersection(normalized_art)
            ):
                for stem in asset_stems:
                    unbounded_animation_candidates.setdefault(stem, set()).add(
                        (art_name, "Art reference")
                    )
        if "buildup" not in duplicate_art_keys.get(art_name, frozenset()):
            buildup_value = normalized_art.get("buildup", "")
            buildup_stems = _image_stems(
                art_name,
                {"Image": buildup_value},
            )
            if buildup_value.strip():
                total_duration_ticks, timing_section = (
                    _building_buildup_duration_ticks(
                        rules_sections,
                        linked_building_rules,
                        duplicate_rules_sections,
                        duplicate_rules_keys,
                    )
                )
                segment = ShpFrameSegment(
                    "Building buildup",
                    0,
                    -1,
                    source_section=art_name,
                    source_key="Buildup",
                    timing_kind=_TIMING_BUILDING_BUILDUP,
                    timing_source_section=timing_section,
                    timing_source_key="BuildupTime",
                    total_duration_ticks=total_duration_ticks,
                    exclude_shadow_frames=True,
                )
                for stem in buildup_stems:
                    add_segment(stem, segment)
        if linked_building_rules:
            leave_rubble = any(
                "leaverubble"
                not in duplicate_rules_keys.get(rules_name, frozenset())
                and _rules_flag_enabled(rules_fields, "leaverubble")
                for rules_name, rules_fields in linked_building_rules
            )
            for rules_name, _rules_fields in linked_building_rules:
                _add_building_ranges(
                    asset_stems,
                    art_name,
                    normalized_art,
                    duplicate_art_keys.get(art_name, frozenset()),
                    add_segment,
                )
            _add_building_static_states(
                asset_stems,
                art_name,
                normalized_art,
                duplicate_art_keys.get(art_name, frozenset()),
                leave_rubble=leave_rubble,
                add_segment=add_segment,
            )
            _add_building_bib_shape_segments(
                art_name,
                normalized_art,
                duplicate_art_keys.get(art_name, frozenset()),
                add_segment=add_segment,
            )
        elif not linked_rules and "foundation" in normalized_art:
            _add_building_ranges(
                asset_stems,
                art_name,
                normalized_art,
                duplicate_art_keys.get(art_name, frozenset()),
                add_segment,
            )
            _add_building_static_states(
                asset_stems,
                art_name,
                normalized_art,
                duplicate_art_keys.get(art_name, frozenset()),
                leave_rubble=False,
                add_segment=add_segment,
            )
            _add_building_bib_shape_segments(
                art_name,
                normalized_art,
                duplicate_art_keys.get(art_name, frozenset()),
                add_segment=add_segment,
            )
        if linked_projectile_rules:
            for rules_name, rules_fields in linked_projectile_rules:
                duplicate_keys = duplicate_rules_keys.get(
                    rules_name,
                    frozenset(),
                )
                if "rot" in duplicate_keys:
                    continue
                rotation_raw = _casefolded_value(rules_fields, "rot")
                rotation = _single_integer(rotation_raw)
                if rotation not in (None, 0):
                    continue
                if rotation_raw is not None and rotation is None:
                    continue
                _add_projectile_range(
                    asset_stems,
                    art_name,
                    normalized_art,
                    duplicate_art_keys.get(art_name, frozenset()),
                    add_segment,
                )
        elif not linked_rules and not projectile_names:
            _add_projectile_range(
                asset_stems,
                art_name,
                normalized_art,
                duplicate_art_keys.get(art_name, frozenset()),
                add_segment,
            )

        if linked_vehicle_rules:
            for rules_name, rules_fields in linked_vehicle_rules:
                if "facings" in duplicate_rules_keys.get(rules_name, ()):
                    continue
                _add_vehicle_ranges(
                    asset_stems,
                    art_name,
                    normalized_art,
                    rules_fields,
                    rules_name,
                    rules_name in aircraft_names,
                    duplicate_art_keys.get(art_name, frozenset()),
                    duplicate_rules_keys.get(rules_name, frozenset()),
                    add_segment,
                    generic_firing_cycle(
                        rules_fields,
                        duplicate_rules_keys.get(rules_name, frozenset()),
                    ),
                )
        elif not vehicle_names and any(
            field in normalized_art
            for field in (
                "startwalkframe",
                "walkframes",
                "startstandframe",
                "standingframes",
            )
        ):
            _add_vehicle_ranges(
                asset_stems,
                art_name,
                normalized_art,
                {},
                art_name,
                False,
                duplicate_art_keys.get(art_name, frozenset()),
                frozenset(),
                add_segment,
                None,
            )

        for rules_name, rules_fields in linked_rules:
            if rules_name in infantry_names:
                if "facings" in duplicate_rules_keys.get(rules_name, ()):
                    continue
                if "sequence" in duplicate_art_keys.get(art_name, ()):
                    continue
                sequence_name = art_fields.get("Sequence", art_name).strip()
                sequence_fields = art_sections.get(sequence_name)
                if (
                    not sequence_name
                    or sequence_name in duplicate_art_sections
                    or sequence_fields is None
                ):
                    continue
                duplicate_keys = duplicate_art_keys.get(
                    sequence_name,
                    frozenset(),
                )
                facings = _positive_integer(
                    _casefolded_value(rules_fields, "facings"),
                    8,
                )
                if facings is None:
                    continue
                _add_infantry_sequences(
                    asset_stems,
                    sequence_name,
                    sequence_fields,
                    duplicate_keys,
                    facings,
                    sequence_timing_defaults,
                    rules_name,
                    rules_fields,
                    duplicate_rules_keys.get(
                        rules_name,
                        frozenset(),
                    ),
                    add_segment,
                    *infantry_cycle_specs(
                        rules_fields,
                        duplicate_rules_keys.get(
                            rules_name,
                            frozenset(),
                        ),
                    ),
                )
        # An explicit Art.Sequence link is meaningful even when the matching
        # Rules registry is absent from a mod's configuration files.
        has_infantry_link = any(
            rules_name in infantry_names
            for rules_name, _rules_fields in linked_rules
        )
        if (
            not has_infantry_link
            and "Sequence" in art_fields
            and "sequence" not in duplicate_art_keys.get(art_name, ())
        ):
            sequence_name = art_fields["Sequence"].strip()
            sequence_fields = art_sections.get(sequence_name)
            if (
                sequence_name
                and sequence_name not in duplicate_art_sections
                and sequence_fields is not None
            ):
                _add_infantry_sequences(
                    asset_stems,
                    sequence_name,
                    sequence_fields,
                    duplicate_art_keys.get(sequence_name, frozenset()),
                    8,
                    sequence_timing_defaults,
                    "",
                    {},
                    frozenset(),
                    add_segment,
                    None,
                    None,
                    None,
                )

    art_section_names_by_folded_name: dict[str, list[str]] = {}
    for art_name in art_sections:
        art_section_names_by_folded_name.setdefault(
            art_name.casefold(),
            [],
        ).append(art_name)
    for owner_name, owner_fields in art_sections.items():
        duplicate_keys = duplicate_art_keys.get(owner_name, frozenset())
        for key, value in owner_fields.items():
            role_name = _ART_ANIMATION_REFERENCE_ROLES.get(key.casefold())
            if role_name is None or key.casefold() in duplicate_keys:
                continue
            for raw_target in value.split(";", 1)[0].split(","):
                target_name = raw_target.strip().strip("\"'")
                if target_name.casefold() in {
                    "yes",
                    "no",
                    "true",
                    "false",
                    "none",
                    "null",
                    "0",
                }:
                    continue
                target_stem = Path(target_name).stem.casefold()
                if (
                    not target_stem
                    or target_name in art_sections
                    or target_stem in art_section_names_by_folded_name
                ):
                    continue
                unbounded_animation_candidates.setdefault(
                    target_stem, set()
                ).add((owner_name, key))

    # Without an Art range definition, keep a single neutral full-resource
    # segment only when no other rule has already segmented that SHP. The key
    # tells us that this is an animation reference, but cannot name an inferred
    # subrange or override ranges supplied by another Art section.
    for stem, candidates in sorted(
        unbounded_animation_candidates.items()
    ):
        if segments_by_asset.get(stem):
            continue
        source_section, source_key = sorted(candidates)[0]
        add_segment(
            stem,
            ShpFrameSegment(
                "Animation",
                0,
                -1,
                source_section=source_section,
                source_key=source_key,
            ),
        )

    configured_segments = {
        stem: tuple(segments)
        for stem, segments in segments_by_asset.items()
    }
    for art_name, art_fields in art_sections.items():
        normalized_fields = {
            key.casefold(): value for key, value in art_fields.items()
        }
        if not _rules_flag_enabled(normalized_fields, "newtheater"):
            continue
        for source_stem in _image_stems(art_name, normalized_fields):
            for variant_stem in new_theater_variant_stems(source_stem):
                if variant_stem in segments_by_asset:
                    continue
                for segment in tuple(segments_by_asset.get(source_stem, ())):
                    add_segment(variant_stem, segment)

    fallback_sources: dict[str, set[str]] = {}
    for source_stem in configured_segments:
        for variant_stem in new_theater_variant_stems(source_stem):
            if (
                variant_stem in direct_art_stems
                or variant_stem in configured_segments
                or variant_stem in segments_by_asset
            ):
                continue
            fallback_sources.setdefault(variant_stem, set()).add(source_stem)
    for variant_stem, source_stems in fallback_sources.items():
        if len(source_stems) != 1:
            continue
        source_stem = next(iter(source_stems))
        for segment in configured_segments[source_stem]:
            add_segment(variant_stem, segment)

    return {
        stem: _nest_segment_openings(tuple(segments))
        for stem, segments in segments_by_asset.items()
        if segments
    }


def _nest_segment_openings(
    segments: tuple[ShpFrameSegment, ...],
) -> tuple[ShpFrameSegment, ...]:  # @arch mix-browser.nest-shp-segment-openings utility | en: Moves strict same-start subranges under their owning frame segment as navigation markers | zh: 将同源同起点的严格子区间作为定位标记挂到所属帧分段下
    opening_parents: dict[ShpFrameSegment, list[ShpFrameSegmentOpening]] = {}
    opening_segments: set[ShpFrameSegment] = set()

    for opening in segments:
        # Same-source prefixes mark an entry point instead of a second range.
        parents = tuple(
            segment
            for segment in segments
            if _is_segment_opening(opening, segment)
        )
        if not parents:
            continue
        parent = max(
            parents,
            key=lambda segment: (
                segment.frame_count < 0,
                segment.frame_count,
            ),
        )
        opening_parents.setdefault(parent, []).append(
            ShpFrameSegmentOpening(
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
                opening.total_duration_ticks,
                opening.exclude_shadow_frames,
            )
        )
        opening_segments.add(opening)

    return tuple(
        replace(
            segment,
            openings=tuple(opening_parents.get(segment, ())),
        )
        for segment in segments
        if segment not in opening_segments
    )


def _is_segment_opening(
    opening: ShpFrameSegment,
    segment: ShpFrameSegment,
) -> bool:
    opening_key = opening.source_key.casefold()
    segment_key = segment.source_key.casefold()
    # Building animation channels are independent named ranges.
    if opening_key in _BUILDING_RANGE_KEY_IDENTITIES:
        return False
    if segment_key in _BUILDING_RANGE_KEY_IDENTITIES:
        return False
    if (
        ("/" in opening_key or "/" in segment_key)
        and opening_key != segment_key
    ):
        return False
    return (
        bool(opening.source_section)
        and opening.source_section.casefold()
        == segment.source_section.casefold()
        and opening is not segment
        and opening.start_frame == segment.start_frame
        and opening.facing_frame_step == segment.facing_frame_step
        and opening.facing_count == segment.facing_count
        and opening.frame_count > 0
        and (
            segment.frame_count < 0
            or opening.frame_count < segment.frame_count
        )
    )


def _add_projectile_range(
    asset_stems: tuple[str, ...],
    art_name: str,
    art_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    add_segment,
) -> None:
    if "voxel" in duplicate_keys:
        return
    voxel_value = art_fields.get("voxel", "").split(";", 1)[0].strip().casefold()
    if voxel_value in {"yes", "true", "1"}:
        return
    if not _PROJECTILE_RANGE_KEYS.issubset(art_fields):
        return
    if _PROJECTILE_RANGE_KEYS.intersection(duplicate_keys):
        return
    start = _single_integer(art_fields.get("animlow", "0"))
    end = _single_integer(art_fields.get("animhigh", "0"))
    if start is None or end is None or start < 0 or end < start:
        return
    raw_frame_delay = art_fields.get("animrate")
    frame_delay = _single_integer(
        raw_frame_delay if raw_frame_delay is not None else "0"
    )
    segment = ShpFrameSegment(
        "Projectile loop",
        start,
        end - start + 1,
        source_section=art_name,
        source_key="AnimLow/AnimHigh",
        frame_delay_ticks=(
            None
            if "animrate" in duplicate_keys
            or frame_delay is None
            or frame_delay < 0
            else frame_delay
        ),
        timing_kind=_TIMING_PROJECTILE,
        timing_source_section=art_name,
        timing_source_key="AnimRate",
    )
    for stem in asset_stems:
        add_segment(stem, segment)


def _add_particle_range(
    asset_stems: tuple[str, ...],
    rules_name: str,
    rules_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    system_behaviors: tuple[str | None, ...],
    add_segment,
) -> None:
    if "startstateai" in duplicate_keys or "endstateai" in duplicate_keys:
        return
    raw_start = _casefolded_value(rules_fields, "startstateai")
    raw_end = _casefolded_value(rules_fields, "endstateai")
    start = 0 if raw_start is None else _single_integer(raw_start)
    end = 0 if raw_end is None else _single_integer(raw_end)
    if (
        start is None
        or end is None
        or start < 0
        or end < start
        or end - start + 1 > _MAX_SEQUENCE_FRAME_COUNT
    ):
        return

    raw_state_advance = _casefolded_value(rules_fields, "stateaiadvance")
    state_advance = (
        None
        if "stateaiadvance" in duplicate_keys
        else _rate_value(raw_state_advance, default=1)
    )
    resolved_delays: set[int | None] = set()
    if not system_behaviors:
        resolved_delays.add(None)
    else:
        # Only Smoke/Gas systems advance the particle AIState via StateAIAdvance.
        for behavior in system_behaviors:
            if behavior in {"smoke", "gas"}:
                resolved_delays.add(state_advance)
            elif behavior in {"fire", "spark", "railgun", "web", "weakgas"}:
                resolved_delays.add(0)
            else:
                resolved_delays.add(None)
    frame_delay = (
        next(iter(resolved_delays))
        if len(resolved_delays) == 1
        else None
    )
    timing_key = (
        "StateAIAdvance"
        if frame_delay is not None and frame_delay > 0
        else "ParticleSystem.BehavesLike"
        if frame_delay == 0
        else "ParticleSystem.BehavesLike/StateAIAdvance"
    )

    segment = ShpFrameSegment(
        "Particle state",
        start,
        end - start + 1,
        source_section=rules_name,
        source_key="StartStateAI/EndStateAI",
        frame_delay_ticks=frame_delay,
        timing_kind=_TIMING_PARTICLE_STATE,
        timing_source_section=rules_name,
        timing_source_key=timing_key,
    )
    for stem in asset_stems:
        add_segment(stem, segment)


def _registry_names(
    rules_sections: Mapping[str, Mapping[str, str]],
    registry_name: str,
) -> set[str]:
    names: set[str] = set()
    for section_name, fields in rules_sections.items():
        if section_name.casefold() != registry_name:
            continue
        for value in fields.values():
            referenced_name = value.split(";", 1)[0].strip().strip("\"'")
            if referenced_name:
                names.add(referenced_name)
    return names


def _image_stems(
    art_name: str,
    art_fields: Mapping[str, str],
) -> tuple[str, ...]:
    image_raw = art_fields.get("Image")
    if image_raw is None:
        return (Path(art_name).stem.casefold(),)
    image_value = image_raw.split(";", 1)[0].strip()
    stems = tuple(
        Path(part.strip().strip("\"'")).stem.casefold()
        for part in image_value.split(",")
        if part.strip().strip("\"'")
    )
    stems = tuple(stem for stem in stems if stem not in {"none", "default"})
    return stems


def _positive_integer(value: str | None, default: int) -> int | None:
    if value is None:
        return default
    try:
        parsed = int(value.split(";", 1)[0].strip())
    except ValueError:
        return None
    if not 1 <= parsed <= _MAX_FACINGS:
        return None
    return parsed


def _integer_tuple(value: str) -> tuple[int, ...] | None:
    raw = value.split(";", 1)[0].split("#", 1)[0].split("//", 1)[0]
    parts = tuple(part.strip() for part in raw.split(","))
    if not parts or any(not part for part in parts):
        return None
    try:
        return tuple(int(part, 10) for part in parts)
    except ValueError:
        return None


def _add_infantry_sequences(
    asset_stems: tuple[str, ...],
    sequence_name: str,
    sequence_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    facings: int,
    sequence_timing_defaults: Mapping[
        str,
        tuple[int | None, bool | None, bool],
    ],
    rules_name: str,
    rules_fields: Mapping[str, str],
    duplicate_rules_keys: frozenset[str],
    add_segment,
    primary_weapon_cycle: tuple[int, str] | None,
    secondary_weapon_cycle: tuple[int, str] | None,
    deployed_weapon_cycle: tuple[int, str] | None,
) -> None:
    for key, value in sequence_fields.items():
        sequence_key = key.casefold()
        if (
            sequence_key not in _DEFAULT_INFANTRY_SEQUENCE_TIMINGS
            or sequence_key in duplicate_keys
        ):
            continue
        raw_value = (
            value.split(";", 1)[0]
            .split("#", 1)[0]
            .split("//", 1)[0]
        )
        parts = tuple(part.strip() for part in raw_value.split(","))
        if len(parts) not in {3, 4} or (len(parts) == 4 and not parts[3]):
            continue
        values = _integer_tuple(",".join(parts[:3]))
        if values is None:
            continue
        # The optional fourth field is direction metadata, not part of the range.
        start, count, facing_step = values[:3]
        facing_count = facings if facing_step > 0 else 1
        if (
            start < 0
            or count <= 0
            or count > _MAX_SEQUENCE_FRAME_COUNT
            or facing_step < 0
            or facing_step > _MAX_SEQUENCE_FRAME_COUNT
        ):
            continue
        (
            sequence_rate,
            sequence_normalized,
            invalid_sequence_timing,
            configured_sequence_default,
        ) = _sequence_rate(
            sequence_key,
            sequence_fields,
            duplicate_keys,
            sequence_timing_defaults,
        )
        rate_key = f"{sequence_key}rate"
        normalized_key = f"{sequence_key}normalized"
        sequence_has_specific_timing = (
            any(
                field.casefold() in {rate_key, normalized_key}
                for field in sequence_fields
            )
            or rate_key in duplicate_keys
            or normalized_key in duplicate_keys
        )
        timing_kind = _TIMING_INFANTRY_SEQUENCE
        timing_source_section = ""
        timing_source_key = ""
        walk_rate_key = "walkrate"
        air_rate_key = "airrate"
        jumpjet_value = _casefolded_value(rules_fields, "jumpjet") or ""
        is_jumpjet = jumpjet_value.split(";", 1)[0].strip().casefold() in {
            "yes",
            "true",
            "1",
        }
        is_airborne_sequence = sequence_key in _AIRBORNE_INFANTRY_SEQUENCES
        air_rate_state_is_uncertain = (
            (is_jumpjet and not is_airborne_sequence)
            or sequence_key in _AIR_STATE_DEPENDENT_INFANTRY_SEQUENCES
        )
        timing_conflict = (
            invalid_sequence_timing
            or rate_key in duplicate_keys
            or normalized_key in duplicate_keys
        )
        if sequence_has_specific_timing:
            timing_source_section = sequence_name
            source_keys = tuple(
                key_name
                for key_name, identity in (
                    (f"{key}Rate", rate_key),
                    (f"{key}Normalized", normalized_key),
                )
                if identity in duplicate_keys
                or any(
                    field.casefold() == identity
                    for field in sequence_fields
                )
            )
            timing_source_key = "/".join(source_keys)
        elif configured_sequence_default:
            timing_source_section = "AudioVisual"
            timing_source_key = f"Sequence.{key}.DefaultRate/DefaultNormalized"
        else:
            timing_source_section = "RA2/YR"
            timing_source_key = f"{key} default sequence timing"
        if (
            rules_name
            and (is_airborne_sequence or air_rate_state_is_uncertain)
            and not sequence_has_specific_timing
            and not configured_sequence_default
        ):
            if air_rate_key in duplicate_rules_keys:
                timing_conflict = True
                timing_kind = "techno-air"
                timing_source_section = rules_name
                timing_source_key = "AirRate"
            else:
                configured_air_rate_raw = _casefolded_value(
                    rules_fields,
                    air_rate_key,
                )
                configured_air_rate = _rate_value(
                    configured_air_rate_raw,
                    default=0,
                )
                if (
                    configured_air_rate is None
                    and configured_air_rate_raw is not None
                ):
                    timing_conflict = True
                    timing_kind = "techno-air"
                    timing_source_section = rules_name
                    timing_source_key = "AirRate"
                elif configured_air_rate is not None and configured_air_rate > 0:
                    if is_airborne_sequence and not air_rate_state_is_uncertain:
                        sequence_rate = configured_air_rate
                        sequence_normalized = False
                        timing_kind = "techno-air"
                    else:
                        timing_conflict = True
                        timing_kind = "techno-air-state"
                    timing_source_section = rules_name
                    timing_source_key = "AirRate"
        elif (
            rules_name
            and sequence_key == "walk"
            and not sequence_has_specific_timing
            and not configured_sequence_default
        ):
            # Generic WalkRate=1 does not replace the infantry sequence default.
            if walk_rate_key in duplicate_rules_keys:
                timing_conflict = True
                timing_kind = _TIMING_TECHNO_WALK
                timing_source_section = rules_name
                timing_source_key = "WalkRate"
            else:
                configured_walk_rate_raw = _casefolded_value(
                    rules_fields,
                    walk_rate_key,
                )
                if configured_walk_rate_raw is not None:
                    configured_walk_rate = _rate_value(
                        configured_walk_rate_raw,
                        default=1,
                        absolute=True,
                    )
                    timing_kind = _TIMING_TECHNO_WALK
                    timing_source_section = rules_name
                    timing_source_key = "WalkRate"
                    if configured_walk_rate is None:
                        timing_conflict = True
                    else:
                        sequence_rate = configured_walk_rate
        if timing_conflict:
            sequence_rate = None
            sequence_normalized = False
        cycle = None
        if sequence_key == "deployedfire":
            cycle = deployed_weapon_cycle
        elif sequence_key in _PRIMARY_FIRE_INFANTRY_SEQUENCES:
            cycle = primary_weapon_cycle
        elif sequence_key in _SECONDARY_FIRE_INFANTRY_SEQUENCES:
            cycle = secondary_weapon_cycle
        segment = ShpFrameSegment(
            key,
            start,
            count,
            facing_step,
            facing_count,
            sequence_name,
            key,
            frame_delay_ticks=sequence_rate,
            frame_delay_normalized=sequence_normalized,
            timing_kind=timing_kind,
            timing_source_section=timing_source_section,
            timing_source_key=timing_source_key,
            cycle_interval_ticks=cycle[0] if cycle is not None else None,
            cycle_group=(
                f"{cycle[1]}::{sequence_key}"
                if cycle is not None
                else ""
            ),
        )
        for stem in asset_stems:
            add_segment(stem, segment)


# @arch mix-browser.infantry-sequence-timing-defaults utility | en: Resolves vanilla and Rules-configured default rates for infantry sequences | zh: 解析 infantry 序列的游戏默认速率和 Rules 配置覆盖值
def _infantry_sequence_timing_defaults(
    rules_sections: Mapping[str, Mapping[str, str]],
    duplicate_rules_sections: frozenset[str],
    duplicate_rules_keys: Mapping[str, frozenset[str]],
) -> dict[str, tuple[int | None, bool | None, bool]]:
    defaults = {
        name: (rate, normalized, False)
        for name, (rate, normalized) in _DEFAULT_INFANTRY_SEQUENCE_TIMINGS.items()
    }
    if any(
        section.casefold() == "audiovisual"
        for section in duplicate_rules_sections
    ):
        return {
            name: (None, None, True)
            for name in defaults
        }
    audio_visual_sections = tuple(
        section
        for section in rules_sections
        if section.casefold() == "audiovisual"
    )
    if len(audio_visual_sections) != 1:
        return defaults
    audio_visual_name = audio_visual_sections[0]
    audio_visual = rules_sections[audio_visual_name]
    duplicate_keys = duplicate_rules_keys.get(audio_visual_name, frozenset())
    values = {
        field.casefold(): value.split(";", 1)[0].strip()
        for field, value in audio_visual.items()
        if field.casefold() not in duplicate_keys
    }
    parsed_defaults = dict(defaults)

    def update_default(
        name: str,
        *,
        rate: int | None = None,
        normalized: bool | None = None,
        update_rate: bool = False,
        update_normalized: bool = False,
    ) -> None:
        previous_rate, previous_normalized, _configured = parsed_defaults.get(
            name,
            (None, None, False),
        )
        parsed_defaults[name] = (
            rate if update_rate else previous_rate,
            normalized if update_normalized else previous_normalized,
            True,
        )

    for field, value in values.items():
        match = re.fullmatch(r"sequence\.(.+)\.defaultrate", field)
        if match is None:
            continue
        try:
            rate = int(value)
        except ValueError:
            rate = None
        if rate is not None and rate < 0:
            rate = None
        update_default(match.group(1), rate=rate, update_rate=True)
    for field, value in values.items():
        match = re.fullmatch(r"sequence\.(.+)\.defaultnormalized", field)
        if match is None:
            continue
        normalized_value = value.casefold()
        normalized = (
            normalized_value in {"yes", "true", "1"}
            if normalized_value in {"yes", "true", "1", "no", "false", "0"}
            else None
        )
        update_default(
            match.group(1),
            normalized=normalized,
            update_normalized=True,
        )
    for key in duplicate_keys:
        match = re.fullmatch(
            r"sequence\.(.+)\.default(rate|normalized)",
            key,
        )
        if match is None:
            continue
        name, field = match.groups()
        update_default(
            name,
            rate=None,
            normalized=None,
            update_rate=field == "rate",
            update_normalized=field == "normalized",
        )
    return parsed_defaults


# @arch mix-browser.infantry-sequence-rate utility | en: Resolves one sequence's rate and Normalized flag from Art overrides and game defaults | zh: 根据 Art 覆盖值和游戏默认值解析单个序列的速率与 Normalized 标记
def _sequence_rate(
    name: str,
    sequence_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    sequence_timing_defaults: Mapping[
        str,
        tuple[int | None, bool | None, bool],
    ],
) -> tuple[int | None, bool | None, bool, bool]:
    normalized_name = name.casefold()
    rate, normalized, configured_default = sequence_timing_defaults.get(
        normalized_name,
        (None, None, False),
    )
    folded_fields = {
        field.casefold(): value for field, value in sequence_fields.items()
    }
    invalid_timing = False
    rate_key = f"{normalized_name}rate"
    if rate_key in duplicate_keys:
        invalid_timing = True
        rate = None
    else:
        configured_rate_raw = folded_fields.get(rate_key)
        if configured_rate_raw is not None:
            try:
                configured_rate = int(
                    configured_rate_raw.split(";", 1)[0].strip()
                )
            except ValueError:
                invalid_timing = True
            else:
                if configured_rate < 0:
                    invalid_timing = True
                else:
                    rate = configured_rate
    normalized_key = f"{normalized_name}normalized"
    if normalized_key in duplicate_keys:
        invalid_timing = True
        normalized = None
    else:
        normalized_raw = folded_fields.get(normalized_key)
        if normalized_raw is not None:
            normalized_value = (
                normalized_raw.split(";", 1)[0].strip().casefold()
            )
            if normalized_value in {"yes", "true", "1", "no", "false", "0"}:
                normalized = normalized_value in {"yes", "true", "1"}
            else:
                invalid_timing = True
    return (
        rate,
        normalized,
        invalid_timing or rate is None or normalized is None,
        configured_default,
    )


def _add_building_ranges(
    asset_stems: tuple[str, ...],
    art_name: str,
    art_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    add_segment,
) -> None:
    normalized = _art_normalized(art_fields, duplicate_keys)
    for key in _BUILDING_RANGE_KEYS:
        if key.casefold() in duplicate_keys:
            continue
        values = _integer_tuple(art_fields.get(key.casefold(), ""))
        if values is None or len(values) != 3:
            continue
        start_offset, encoded_count, interval = values
        if start_offset < 0:
            continue
        start = start_offset
        count = encoded_count - 2
        if (
            start < 0
            or count <= 0
            or count > _MAX_SEQUENCE_FRAME_COUNT
        ):
            continue
        segment = ShpFrameSegment(
            key,
            start,
            count,
            source_section=art_name,
            source_key=key,
            frame_delay_ticks=(
                None if normalized is None or interval <= 0 else interval
            ),
            frame_delay_normalized=normalized is True,
            timing_kind=_TIMING_BUILDING_CHANNEL,
            timing_source_section=art_name,
            timing_source_key=key,
        )
        for stem in asset_stems:
            add_segment(stem, segment)


def _add_building_static_states(
    asset_stems: tuple[str, ...],
    art_name: str,
    art_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    *,
    leave_rubble: bool,
    add_segment,
) -> None:
    if "simpledamage" in duplicate_keys:
        return
    simple_damage = _casefolded_value(art_fields, "simpledamage")
    if simple_damage is not None:
        simple_damage = simple_damage.split(";", 1)[0].strip().casefold()
        if simple_damage not in {"yes", "true", "1", "no", "false", "0"}:
            return
        has_simple_damage = simple_damage in {"yes", "true", "1"}
    else:
        has_simple_damage = True

    states = [("Building intact", 0)]
    if has_simple_damage:
        states.append(("Building damaged", 1))
    states.append(("Unused extra damage", 2))
    if leave_rubble:
        states.append(("Building rubble", 3))
    animated_frames: set[int] = set()
    for key in _BUILDING_RANGE_KEYS:
        if key.casefold() in duplicate_keys:
            continue
        values = _integer_tuple(art_fields.get(key.casefold(), ""))
        if values is None or len(values) != 3:
            continue
        start, encoded_count, _interval = values
        count = encoded_count - 2
        if start >= 0 and 0 < count <= _MAX_SEQUENCE_FRAME_COUNT:
            animated_frames.update(range(start, start + count))
    for name, frame_index in states:
        if frame_index in animated_frames:
            continue
        segment = ShpFrameSegment(
            name,
            frame_index,
            1,
            source_section=art_name,
            source_key=(
                "SimpleDamage"
                if frame_index == 1
                else "LeaveRubble"
                if frame_index == 3 and leave_rubble
                else "ExtraDamageStage (unused)"
                if frame_index == 2
                else "building frame convention"
            ),
        )
        for stem in asset_stems:
            add_segment(stem, segment)


def _add_building_bib_shape_segments(
    art_name: str,
    art_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    *,
    add_segment,
) -> None:
    if "bibshape" in duplicate_keys:
        return
    simple_damage = _casefolded_value(art_fields, "simpledamage")
    if simple_damage is not None:
        simple_damage = simple_damage.split(";", 1)[0].strip().casefold()
        if simple_damage not in {"yes", "true", "1", "no", "false", "0"}:
            return
        has_simple_damage = simple_damage in {"yes", "true", "1"}
    else:
        has_simple_damage = True
    bib_shape_stems = _image_stems(
        art_name,
        {"Image": art_fields.get("bibshape", "")},
    )
    if not bib_shape_stems:
        return
    # The BibShape state rows are separate from any appended shadow frames.
    states = [("Building base intact", 0, "BibShape")]
    if has_simple_damage:
        states.append(("Building base damaged", 1, "BibShape SimpleDamage"))
    for name, start_frame, source_key in states:
        segment = ShpFrameSegment(
            name,
            start_frame,
            1,
            source_section=art_name,
            source_key=source_key,
        )
        for stem in bib_shape_stems:
            add_segment(stem, segment)


def _add_animation_ranges(
    asset_stems: tuple[str, ...],
    art_name: str,
    art_fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
    role_name: str | None,
    add_segment,
) -> None:
    values = {
        key: (
            None
            if key in duplicate_keys
            else _single_integer(art_fields.get(key))
        )
        for key in _ANIMATION_RANGE_KEYS
    }
    if not any(key in art_fields for key in _ANIMATION_RANGE_KEYS):
        return
    if _ANIMATION_RANGE_KEYS.intersection(duplicate_keys):
        return

    start = values["start"]
    end_offset = values["end"]
    loop_start = values["loopstart"]
    loop_end = values["loopend"]
    configured_loop_count = values["loopcount"]
    if "loopcount" in art_fields and configured_loop_count is None:
        return
    if configured_loop_count is not None and configured_loop_count < -1:
        return
    if start is None:
        start = 0
    if (
        start < 0
        or (end_offset is not None and end_offset < 0)
        or (loop_start is not None and loop_start < 0)
        or (loop_start is not None and loop_start < start)
    ):
        return

    animation_end = (
        start + end_offset
        if end_offset is not None and end_offset > 0
        else -1
    )
    # LoopCount applies to the range that follows LoopStart.  A missing value
    # has the engine's one-pass default.
    loop_count = (
        configured_loop_count
        if configured_loop_count is not None
        else 1
    )
    definitions: list[tuple[str, int, int, int]] = []
    if loop_start is not None and loop_start >= start:
        first_end = loop_start
        if animation_end >= 0:
            first_end = min(first_end, animation_end)
        if first_end > start:
            definitions.append(("First pass", start, first_end - start, 1))

        resolved_loop_end = loop_end
        if resolved_loop_end is not None and resolved_loop_end < 0:
            resolved_loop_end = animation_end
        if resolved_loop_end is None:
            resolved_loop_end = animation_end
        if animation_end >= 0 and resolved_loop_end >= 0:
            resolved_loop_end = min(resolved_loop_end, animation_end)
        if resolved_loop_end is not None and resolved_loop_end > loop_start:
            definitions.append(
                ("Loop", loop_start, resolved_loop_end - loop_start, loop_count)
            )
        elif (
            loop_end is not None
            and loop_end >= 0
            and loop_start + 1 > loop_end
            and (animation_end < 0 or loop_start < animation_end)
        ):
            definitions.append(("Loop", loop_start, 1, loop_count))
        elif resolved_loop_end == -1:
            definitions.append(("Loop", loop_start, -1, loop_count))
        if (
            loop_count != -1
            and resolved_loop_end is not None
            and resolved_loop_end >= 0
            and (
                animation_end < 0
                or animation_end > resolved_loop_end
            )
        ):
            tail_count = (
                animation_end - resolved_loop_end
                if animation_end >= 0
                else -1
            )
            if tail_count != 0:
                definitions.append(
                    ("After loop", resolved_loop_end, tail_count, 1)
                )
    elif animation_end > start:
        definitions.append(
            ("Animation", start, animation_end - start, loop_count)
        )
    elif loop_end is not None and loop_end > start:
        definitions.append(("Animation", start, loop_end - start, loop_count))
    elif loop_end is not None and loop_end < 0:
        definitions.append(("Animation", start, -1, loop_count))
    elif "start" in art_fields:
        definitions.append(("Animation", start, -1, loop_count))

    for name, segment_start, count, segment_loop_count in definitions:
        display_name = (
            f"{role_name} {name.casefold()}"
            if role_name is not None
            and len(definitions) > 1
            and name.casefold() in {"first pass", "loop", "after loop"}
            else role_name or name
        )
        source_keys = tuple(
            key
            for key in (
                "Start",
                "End",
                "LoopStart",
                "LoopEnd",
                "LoopCount",
            )
            if key.casefold() in art_fields
        )
        segment = ShpFrameSegment(
            display_name,
            segment_start,
            count,
            source_section=art_name,
            source_key="/".join(source_keys),
            loop_count=segment_loop_count,
        )
        for stem in asset_stems:
            add_segment(stem, segment)


def _add_vehicle_ranges(
    asset_stems: tuple[str, ...],
    art_name: str,
    art_fields: Mapping[str, str],
    rules_fields: Mapping[str, str],
    rules_name: str,
    is_aircraft: bool,
    duplicate_art_keys: frozenset[str],
    duplicate_rules_keys: frozenset[str],
    add_segment,
    firing_cycle: tuple[int, str] | None,
) -> None:
    facings = _positive_integer(
        _casefolded_value(rules_fields, "facings"),
        32,
    )
    if facings is None:
        return
    walk_rate_raw = _casefolded_value(rules_fields, "walkrate")
    walk_rate = _rate_value(
        walk_rate_raw,
        default=1,
        absolute=True,
    )
    idle_rate_raw = _casefolded_value(rules_fields, "idlerate")
    idle_rate = _rate_value(
        idle_rate_raw,
        default=0,
    )
    is_jumpjet = (
        (_casefolded_value(rules_fields, "jumpjet") or "")
        .strip()
        .casefold()
        in {"yes", "true", "1"}
    )
    can_be_airborne = is_aircraft or is_jumpjet
    air_rate_raw = (
        _casefolded_value(rules_fields, "airrate")
        if can_be_airborne
        else None
    )
    air_rate = (
        _rate_value(
            air_rate_raw,
            default=0,
        )
        if air_rate_raw is not None
        else 0
    )
    walk_rate_conflict = (
        "walkrate" in duplicate_rules_keys
        or (walk_rate_raw is not None and walk_rate is None)
    )
    idle_rate_conflict = (
        "idlerate" in duplicate_rules_keys
        or (idle_rate_raw is not None and idle_rate is None)
    )
    air_rate_conflict = (
        "airrate" in duplicate_rules_keys
        or (air_rate_raw is not None and air_rate is None)
    )

    def timing_for_state(
        ground_rate: int | None,
        ground_conflict: bool,
        ground_key: str,
        airborne_state: bool | None,
    ) -> tuple[int | None, str, str]:
        if airborne_state is True and air_rate_conflict:
            return None, "techno-air", "AirRate"
        if airborne_state is True and air_rate is not None and air_rate > 0:
            return air_rate, "techno-air", "AirRate"
        if (
            airborne_state is None
            and can_be_airborne
            and (air_rate_conflict or (air_rate is not None and air_rate > 0))
        ):
            return None, "techno-air-state", f"{ground_key}/AirRate"
        return (
            None if ground_conflict else ground_rate,
            _TIMING_TECHNO_WALK
            if ground_key == "WalkRate"
            else _TIMING_TECHNO_IDLE,
            ground_key,
        )

    start_walk = _single_integer(art_fields.get("startwalkframe"))
    walk_count = _single_integer(art_fields.get("walkframes"))
    if (
        "startwalkframe" not in duplicate_art_keys
        and "walkframes" not in duplicate_art_keys
        and start_walk is not None
        and walk_count is not None
        and walk_count > 0
    ):
        walk_timing, timing_kind, timing_key = timing_for_state(
            walk_rate,
            walk_rate_conflict,
            "WalkRate",
            True if is_aircraft else None if is_jumpjet else False,
        )
        _add_facing_segment(
            asset_stems,
            "Walk",
            start_walk,
            walk_count,
            facings,
            art_name,
            "StartWalkFrame/WalkFrames",
            add_segment,
            frame_delay_ticks=walk_timing,
            timing_kind=timing_kind,
            timing_source_section=rules_name,
            timing_source_key=timing_key,
        )

    standing_count = _single_integer(art_fields.get("standingframes"))
    start_stand = _single_integer(art_fields.get("startstandframe"))
    if (
        standing_count == 0
        and "standingframes" not in duplicate_art_keys
        and "startwalkframe" not in duplicate_art_keys
        and "walkframes" not in duplicate_art_keys
        and start_walk is not None
        and walk_count
    ):
        stand_timing, timing_kind, timing_key = timing_for_state(
            idle_rate,
            idle_rate_conflict,
            "IdleRate",
            None if is_jumpjet and not is_aircraft else False,
        )
        _add_facing_segment(
            asset_stems,
            "Stand",
            start_walk,
            1,
            facings,
            art_name,
            "StartWalkFrame/WalkFrames",
            add_segment,
            facing_frame_step=walk_count,
            frame_delay_ticks=stand_timing,
            timing_kind=timing_kind,
            timing_source_section=rules_name,
            timing_source_key=timing_key,
        )
    elif (
        standing_count is not None
        and standing_count > 0
        and start_stand is not None
        and "standingframes" not in duplicate_art_keys
        and "startstandframe" not in duplicate_art_keys
    ):
        stand_timing, timing_kind, timing_key = timing_for_state(
            idle_rate,
            idle_rate_conflict,
            "IdleRate",
            True if is_aircraft else None if is_jumpjet else False,
        )
        _add_facing_segment(
            asset_stems,
            "Stand",
            start_stand,
            standing_count,
            facings,
            art_name,
            "StartStandFrame/StandingFrames",
            add_segment,
            frame_delay_ticks=stand_timing,
            timing_kind=timing_kind,
            timing_source_section=rules_name,
            timing_source_key=timing_key,
        )

    start_firing = _single_integer(art_fields.get("startfiringframe"))
    firing_count = _single_integer(art_fields.get("firingframes"))
    if (
        "startfiringframe" not in duplicate_art_keys
        and "firingframes" not in duplicate_art_keys
        and start_firing is not None
        and firing_count is not None
        and firing_count > 0
    ):
        _add_facing_segment(
            asset_stems,
            "Fire",
            start_firing,
            firing_count,
            facings,
            art_name,
            "StartFiringFrame/FiringFrames",
            add_segment,
            timing_kind="techno-firing",
            timing_source_section=rules_name,
            timing_source_key="FiringFrames",
            cycle_interval_ticks=(firing_cycle[0] if firing_cycle else None),
            cycle_group=(firing_cycle[1] if firing_cycle else ""),
        )


def _add_facing_segment(
    asset_stems: tuple[str, ...],
    name: str,
    start: int,
    count: int,
    facings: int,
    source_section: str,
    source_key: str,
    add_segment,
    *,
    facing_frame_step: int | None = None,
    frame_delay_ticks: int | None = None,
    frame_delay_normalized: bool = False,
    timing_kind: str = "",
    timing_source_section: str = "",
    timing_source_key: str = "",
) -> None:
    if start < 0 or count <= 0 or count > _MAX_SEQUENCE_FRAME_COUNT:
        return
    segment = ShpFrameSegment(
        name,
        start,
        count,
        facing_frame_step if facing_frame_step is not None else count,
        facings,
        source_section,
        source_key,
        frame_delay_ticks=frame_delay_ticks,
        frame_delay_normalized=frame_delay_normalized,
        timing_kind=timing_kind,
        timing_source_section=timing_source_section,
        timing_source_key=timing_source_key,
    )
    for stem in asset_stems:
        add_segment(stem, segment)


def _single_integer(value: str | None) -> int | None:
    values = _integer_tuple(value or "")
    if values is None or len(values) != 1:
        return None
    return values[0]


def _rate_value(
    value: str | None,
    *,
    default: int,
    absolute: bool = False,
) -> int | None:
    if value is None:
        return default
    parsed = _single_integer(value)
    if parsed is None:
        return None
    if absolute:
        return abs(parsed) if parsed != 0 else None
    return parsed if parsed >= 0 else None


def _art_normalized(
    fields: Mapping[str, str],
    duplicate_keys: frozenset[str],
) -> bool | None:
    if "normalized" in duplicate_keys:
        return None
    value = _casefolded_value(fields, "normalized")
    if value is None:
        return False
    normalized_value = value.split(";", 1)[0].strip().casefold()
    if normalized_value in {"yes", "true", "1"}:
        return True
    if normalized_value in {"no", "false", "0"}:
        return False
    return None


def _casefolded_value(
    fields: Mapping[str, str],
    key: str,
) -> str | None:
    return next(
        (value for field, value in fields.items() if field.casefold() == key),
        None,
    )


def _building_buildup_duration_ticks(
    rules_sections: Mapping[str, Mapping[str, str]],
    linked_building_rules: list[tuple[str, Mapping[str, str]]],
    duplicate_rules_sections: frozenset[str],
    duplicate_rules_keys: Mapping[str, frozenset[str]],
) -> tuple[Fraction | None, str]:
    general_matches = tuple(
        (name, fields)
        for name, fields in rules_sections.items()
        if name.casefold() == "general"
    )
    if any(
        name.casefold() == "general"
        for name in duplicate_rules_sections
    ):
        return None, "General"
    if len(general_matches) > 1:
        return None, ""
    if general_matches:
        general_name, general_fields = general_matches[0]
        if (
            general_name in duplicate_rules_sections
            or "builduptime"
            in duplicate_rules_keys.get(general_name, frozenset())
        ):
            return None, general_name
        raw_general_duration = _casefolded_value(
            general_fields,
            "builduptime",
        )
        general_duration = (
            _buildup_time_to_ticks(raw_general_duration)
            if raw_general_duration is not None
            else Fraction(45, 1)
        )
        general_source = general_name
    else:
        # The documented vanilla default is 0.05 minutes. The engine's
        # minute-based game times use the 15-FPS reference (900 ticks/minute).
        general_duration = Fraction(45, 1)
        general_source = "General"
    if general_duration is None:
        return None, general_source

    duration_sources: list[tuple[Fraction | None, str]] = []
    for rules_name, rules_fields in linked_building_rules:
        duplicate_keys = duplicate_rules_keys.get(
            rules_name,
            frozenset(),
        )
        if (
            rules_name in duplicate_rules_sections
            or "builduptime" in duplicate_keys
        ):
            duration_sources.append((None, rules_name))
            continue
        raw_duration = _casefolded_value(rules_fields, "builduptime")
        if raw_duration is None:
            duration_sources.append((general_duration, general_source))
        else:
            duration_sources.append(
                (_buildup_time_to_ticks(raw_duration), rules_name)
            )

    if not duration_sources:
        return general_duration, general_source
    durations = {duration for duration, _source in duration_sources}
    if len(durations) != 1 or None in durations:
        return None, ""
    duration = next(iter(durations))
    assert duration is not None
    source_names = {source for _value, source in duration_sources}
    source_name = (
        next(iter(source_names))
        if len(source_names) == 1
        else general_source
    )
    return duration, source_name


def _buildup_time_to_ticks(value: str) -> Fraction | None:
    raw_value = value.split(";", 1)[0].strip()
    if not raw_value:
        return None
    try:
        minutes = Fraction(raw_value)
    except (ValueError, ZeroDivisionError):
        return None
    if minutes <= 0:
        return None
    return minutes * 900


def _rules_flag_enabled(fields: Mapping[str, str], key: str) -> bool:
    raw_value = _casefolded_value(fields, key)
    return (
        raw_value is not None
        and raw_value.split(";", 1)[0].strip().casefold()
        in {"yes", "true", "1"}
    )
