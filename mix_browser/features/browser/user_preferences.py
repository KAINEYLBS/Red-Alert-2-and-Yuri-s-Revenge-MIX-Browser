from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QT_TRANSLATE_NOOP

from mix_browser.features.browser.animation_timing import (
    ANIMATION_LOOP_FOLLOW_SEGMENT,
    ANIMATION_LOOP_IGNORE_SEGMENT,
    DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
    DEFAULT_ANIMATION_FIXED_INTERVAL_MS,
    DEFAULT_ANIMATION_GAME_MODE,
    DEFAULT_ANIMATION_PLAYBACK_MODE,
    DEFAULT_ANIMATION_SPEED_LEVEL,
    DEFAULT_ANIMATION_LOOP_MODE,
    DEFAULT_ANIMATION_LOOP_ENABLED,
    MAX_ANIMATION_FIXED_INTERVAL_MS,
    MAX_CUSTOM_ANIMATION_FPS,
)
from mix_browser.features.browser.shp_frame_export_preferences import (
    SHP_FRAME_EXPORT_PREFERENCE_PREFIX,
    SHP_FRAME_EXPORT_PREFERENCES,
)
from mix_browser.shared.application_settings import (
    DIALOG_TRANSITIONS_ENABLED_KEY,
    SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
)
from mix_browser.shared.user_preferences import (
    PreferenceChoice,
    UserPreferenceDefinition,
)


def _bool(
    key: str,
    label: str,
    page: str,
    group: str,
    default: bool,
    *,
    description: str | None = None,
    tooltip: str | None = None,
) -> UserPreferenceDefinition:
    return UserPreferenceDefinition(
        key,
        label,
        page,
        group,
        default,
        "boolean",
        bool,
        description=description,
        tooltip=tooltip,
    )


def _choice(
    key: str,
    label: str,
    page: str,
    group: str,
    default: object,
    choices: tuple[tuple[str, object], ...],
    *,
    tooltip: str | None = None,
) -> UserPreferenceDefinition:
    return UserPreferenceDefinition(
        key,
        label,
        page,
        group,
        default,
        "choice",
        str if isinstance(default, str) else int,
        tuple(PreferenceChoice(*choice) for choice in choices),
        tooltip=tooltip,
    )


def _integer(
    key: str,
    label: str,
    page: str,
    group: str,
    default: int,
    minimum: int,
    maximum: int,
    *,
    tooltip: str | None = None,
) -> UserPreferenceDefinition:
    return UserPreferenceDefinition(
        key,
        label,
        page,
        group,
        default,
        "integer",
        int,
        minimum=minimum,
        maximum=maximum,
        tooltip=tooltip,
    )


def _custom_editor(
    key: str,
    label: str,
    page: str,
    group: str,
    default: object,
    value_type: type | None = None,
) -> UserPreferenceDefinition:
    return UserPreferenceDefinition(
        key,
        label,
        page,
        group,
        default,
        "custom",
        value_type,
    )


_AUTO_PLAY_LABELS = (
    (
        "shp_animations",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Auto-play SHP animations"),
        False,
        QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Automatically play SHP animations when previewed",
        ),
    ),
    (
        "hva_animations",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Auto-play HVA animations"),
        False,
        QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Automatically play HVA animations when previewed",
        ),
    ),
    (
        "audio",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Auto-play audio"),
        False,
        QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Automatically play audio when previewed",
        ),
    ),
    (
        "video",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Auto-play video"),
        False,
        QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Automatically play video when previewed",
        ),
    ),
)

PREFERENCE_UI_TRANSLATIONS = (
    QT_TRANSLATE_NOOP("PreferencesDialog", "Choose color"),
    QT_TRANSLATE_NOOP(
        "PreferencesDialog",
        "Restart the application to apply the selected language.",
    ),
)


_BROWSER_BASE_USER_PREFERENCES = (
    _choice(
        "ui/language",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Language"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "General"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Interface language"),
        "system",
        (
            (QT_TRANSLATE_NOOP("PreferencesDialog", "System default"), "system"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "English"), "en"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Chinese (Simplified)"), "zh_CN"),
        ),
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose the application language. Restart the application to apply the change.",
        ),
    ),
    _bool(
        DIALOG_TRANSITIONS_ENABLED_KEY,
        QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Animate dialog and progress prompt transitions",
        ),
        QT_TRANSLATE_NOOP("PreferencesDialog", "General"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Transitions"),
        True,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Fade application dialogs and progress prompts in and out together with their dimmed backgrounds. Native file pickers are not animated.",
        ),
    ),
    *(
        _bool(
            f"preview/autoPlay/{key}",
            label,
            QT_TRANSLATE_NOOP("PreferencesDialog", "Playback"),
            QT_TRANSLATE_NOOP("PreferencesDialog", "Automatic playback"),
            default,
            tooltip=tooltip,
        )
        for key, label, default, tooltip in _AUTO_PLAY_LABELS
    ),
    _custom_editor(
        "mixNameSources/xcc",
        "Use bundled XCC name lists",
        "MIX Name Sources",
        "Name database sources",
        True,
        bool,
    ),
    _custom_editor(
        "mixNameSources/community",
        "Use CnCNet MIX name database",
        "MIX Name Sources",
        "Name database sources",
        False,
        bool,
    ),
    _custom_editor(
        "mixNameSources/game",
        "Name database game",
        "MIX Name Sources",
        "Name database sources",
        "ra2yr",
        str,
    ),
    _custom_editor(
        "preview/paletteGameDirectory",
        "RA2/YR game directory",
        "Palette Sources",
        "RA2/YR game directory",
        "",
        str,
    ),
    _custom_editor(
        "preview/paletteTheater",
        "Map theater for previews",
        "Palette Sources",
        "Map theater for previews",
        "auto",
        str,
    ),
    _custom_editor(
        "preview/paletteLibrary",
        "User palette library",
        "Palette Sources",
        "User palette library",
        "[]",
        str,
    ),
    _bool(
        "preview/paletteUseCategories",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Group palette candidates by use"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Palette candidates"),
        True,
        description=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Uses follow Art references and built-in palette rules. Multi-use palettes appear in each matching group.",
        ),
    ),
    _choice(
        "preview/animationPlayback/mode",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Playback timing mode"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Animation timing"),
        DEFAULT_ANIMATION_PLAYBACK_MODE,
        (
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Fixed interval"), "fixed"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "RA2/YR speed rules"), "ra2yr"),
        ),
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose whether preview animations use a fixed frame duration or RA2/YR speed rules.",
        ),
    ),
    _choice(
        "preview/animationPlayback/gameMode",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Game mode"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Animation timing"),
        DEFAULT_ANIMATION_GAME_MODE,
        (
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Single-player"), "single-player"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Multiplayer"), "multiplayer"),
        ),
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose which RA2/YR speed table is used for animation preview timing.",
        ),
    ),
    _integer(
        "preview/animationPlayback/speedLevel",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Speed level"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Animation timing"),
        DEFAULT_ANIMATION_SPEED_LEVEL,
        0,
        6,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Set the RA2/YR animation speed level used for preview timing.",
        ),
    ),
    _integer(
        "preview/animationPlayback/customSpeedFps",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Custom speed level FPS"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Animation timing"),
        DEFAULT_ANIMATION_CUSTOM_SPEED_FPS,
        1,
        MAX_CUSTOM_ANIMATION_FPS,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Set the FPS for custom speed level 6 in single-player mode.",
        ),
    ),
    _integer(
        "preview/animationPlayback/fixedIntervalMs",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Fixed frame duration (ms)"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Animation timing"),
        DEFAULT_ANIMATION_FIXED_INTERVAL_MS,
        1,
        MAX_ANIMATION_FIXED_INTERVAL_MS,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Set how long each animation frame is shown in fixed-interval mode.",
        ),
    ),
    _bool(
        "preview/animationPlayback/loopEnabled",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Loop animation"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Animation timing"),
        DEFAULT_ANIMATION_LOOP_ENABLED,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Repeat the animation sequence after it reaches the end.",
        ),
    ),
    _choice(
        "preview/animationPlayback/loopMode",
        QT_TRANSLATE_NOOP("PreferencesDialog", "SHP segment loop mode"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Animation timing"),
        DEFAULT_ANIMATION_LOOP_MODE,
        (
            (
                QT_TRANSLATE_NOOP(
                    "PreferencesDialog",
                    "Ignore segment loop rules",
                ),
                ANIMATION_LOOP_IGNORE_SEGMENT,
            ),
            (
                QT_TRANSLATE_NOOP(
                    "PreferencesDialog",
                    "Follow segment loop rules (fall back to SHP order when missing)",
                ),
                ANIMATION_LOOP_FOLLOW_SEGMENT,
            ),
        ),
    ),
    _choice(
        "preview/background/mode",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview background"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        "checkerboard",
        (
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Checkerboard"), "checkerboard"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Dark"), "dark"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Light"), "light"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Green"), "green"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Custom"), "custom"),
        ),
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Changes the preview background; it does not remove colors from the asset.",
        ),
    ),
    UserPreferenceDefinition(
        "preview/background/customColor",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Custom preview background color"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        "#00a000",
        "color",
        str,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose preview background color",
        ),
    ),
    UserPreferenceDefinition(
        "preview/shpShadowColor",
        QT_TRANSLATE_NOOP("PreferencesDialog", "SHP shadow color"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        "#000000",
        "color",
        str,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose the RGB color used for SHP shadow pixels. Shadow opacity remains fixed.",
        ),
    ),
    _bool(
        "preview/showAssetBoundaries",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Show asset boundaries"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        False,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Draw an outline around the asset in the preview when its format provides bounds.",
        ),
    ),
    _bool(
        "preview/transparentIndexIsTransparent",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Treat the transparent palette index as transparent"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        False,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "When checked, the format-defined transparent palette index is transparent; when unchecked, its palette color is shown.",
        ),
    ),
    _bool(
        "preview/shpSegments/disableDropdownWheel",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Disable wheel changes in SHP segment selectors"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview behavior"),
        False,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Prevent the mouse wheel from changing combo-box values in this window.",
        ),
    ),
    _bool(
        SHP_SEGMENTS_PRESETS_EXEMPT_FROM_MULTI_SELECT_KEY,
        QT_TRANSLATE_NOOP("PreferencesDialog", "Presets do not count as multi-select"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview behavior"),
        True,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "When unchecked, applying a preset also enables multi-select.",
        ),
    ),
    _choice(
        "preview/voxelViewMode",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Voxel view mode"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview behavior"),
        "oblique",
        (
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Oblique"), "oblique"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Free rotation"), "free-rotation"),
        ),
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose how to navigate VXL and HVA model previews.",
        ),
    ),
    _bool(
        "browser/searchStopOnExactNameMatch",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Stop when an exact full filename matches"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Search"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Name matching"),
        False,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Stop only when the search matches the entire result filename, including its extension.",
        ),
    ),
)


# Export preview preferences use separate stored values but mirror the main preview controls.
# Reuse the matching preview preference's help text by its relative key.
# @arch mix-browser.inherit-preview-preference-help utility | en: Copies help text to mirrored export-preview preferences | zh: 为镜像的导出预览首选项复用说明文案
def _inherit_export_preview_preference_tooltips(
    preferences: tuple[UserPreferenceDefinition, ...],
) -> tuple[UserPreferenceDefinition, ...]:
    source_by_key = {
        definition.key: definition
        for definition in _BROWSER_BASE_USER_PREFERENCES
    }
    inherited: list[UserPreferenceDefinition] = []
    for definition in preferences:
        if not definition.key.startswith(
            SHP_FRAME_EXPORT_PREFERENCE_PREFIX + "preview/"
        ) or definition.tooltip:
            inherited.append(definition)
            continue
        source_key = definition.key.removeprefix(
            SHP_FRAME_EXPORT_PREFERENCE_PREFIX
        )
        source = source_by_key.get(source_key)
        tooltip = None
        if source is not None:
            tooltip = source.tooltip or source.description
        inherited.append(
            replace(definition, tooltip=tooltip)
            if tooltip
            else definition
        )
    return tuple(inherited)


BROWSER_USER_PREFERENCES = (
    *_BROWSER_BASE_USER_PREFERENCES,
    *_inherit_export_preview_preference_tooltips(
        SHP_FRAME_EXPORT_PREFERENCES
    ),
)

_BROWSER_PREFERENCES_BY_KEY = {
    definition.key: definition for definition in BROWSER_USER_PREFERENCES
}


# @arch mix-browser.browser-preference-tooltip utility | en: Looks up shared help text for a browser preference | zh: 查询浏览器首选项的共用说明
def browser_preference_tooltip(key: str) -> str | None:
    definition = _BROWSER_PREFERENCES_BY_KEY.get(key)
    if definition is None:
        return None
    return definition.tooltip or definition.description
