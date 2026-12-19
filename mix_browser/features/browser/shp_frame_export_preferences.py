from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QT_TRANSLATE_NOOP

from mix_browser.features.browser.asset_preview import DEFAULT_SHP_SHADOW_COLOR
from mix_browser.features.browser.shp_frame_export import (
    DEFAULT_MINIMUM_FRAME_DIGITS,
    MAX_MINIMUM_FRAME_DIGITS,
)
from mix_browser.shared.user_preferences import (
    PreferenceChoice,
    UserPreferenceDefinition,
)


SHP_FRAME_EXPORT_PREFERENCE_PREFIX = "browser/shpFrameExport/"
SHP_FRAME_EXPORT_PREVIEW_PREFERENCE_PREFIX = (
    SHP_FRAME_EXPORT_PREFERENCE_PREFIX + "preview/"
)
_PAGE = QT_TRANSLATE_NOOP("PreferencesDialog", "SHP Frame Export")


def _choice_preference(
    key: str,
    label: str,
    group: str,
    default: object,
    choices: tuple[tuple[str, object], ...],
    *,
    reset_group: str,
    tooltip: str | None = None,
) -> UserPreferenceDefinition:
    return UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREFERENCE_PREFIX + key,
        label,
        _PAGE,
        group,
        default,
        "choice",
        type(default),
        tuple(
            PreferenceChoice(choice_label, choice_value)
            for choice_label, choice_value in choices
        ),
        reset_group=reset_group,
        tooltip=tooltip,
    )


def _boolean_preference(
    key: str,
    label: str,
    group: str,
    default: bool,
    *,
    reset_group: str,
    tooltip: str | None = None,
) -> UserPreferenceDefinition:
    return UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREFERENCE_PREFIX + key,
        label,
        _PAGE,
        group,
        default,
        "boolean",
        bool,
        reset_group=reset_group,
        tooltip=tooltip,
    )


def _integer_preference(
    key: str,
    label: str,
    group: str,
    default: int,
    minimum: int,
    maximum: int,
    *,
    reset_group: str,
    tooltip: str | None = None,
) -> UserPreferenceDefinition:
    return UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREFERENCE_PREFIX + key,
        label,
        _PAGE,
        group,
        default,
        "integer",
        int,
        minimum=minimum,
        maximum=maximum,
        reset_group=reset_group,
        tooltip=tooltip,
    )


@dataclass(frozen=True, slots=True)
class ShpFrameExportParameterSpec:  # @arch mix-browser.shp-export-parameter-spec model | en: Describes one SHP frame export parameter and the formats that use it | zh: 描述一个 SHP 帧导出参数及其适用格式
    setting_name: str
    preference: UserPreferenceDefinition
    formats: tuple[str, ...]
    dialog_label: str
    suffix: str = ""
    step: int = 1
    step_by_format: tuple[tuple[str, int], ...] = ()
    minimum_by_format: tuple[tuple[str, int], ...] = ()
    maximum_by_format: tuple[tuple[str, int], ...] = ()
    enabled_by: str | None = None
    enabled_value: object | None = None

    def minimum_for_format(self, image_format: str) -> int:
        return dict(self.minimum_by_format).get(
            image_format,
            self.preference.minimum or 0,
        )

    def step_for_format(self, image_format: str) -> int:
        return dict(self.step_by_format).get(image_format, self.step)

    def maximum_for_format(self, image_format: str) -> int:
        return dict(self.maximum_by_format).get(
            image_format,
            self.preference.maximum or 0,
        )


def _parameter(
    setting_name: str,
    preference: UserPreferenceDefinition,
    formats: tuple[str, ...],
    dialog_label: str,
    *,
    suffix: str = "",
    step: int = 1,
    step_by_format: tuple[tuple[str, int], ...] = (),
    minimum_by_format: tuple[tuple[str, int], ...] = (),
    maximum_by_format: tuple[tuple[str, int], ...] = (),
    enabled_by: str | None = None,
    enabled_value: object | None = None,
) -> ShpFrameExportParameterSpec:
    return ShpFrameExportParameterSpec(
        setting_name,
        preference,
        formats,
        dialog_label,
        suffix,
        step,
        step_by_format,
        minimum_by_format,
        maximum_by_format,
        enabled_by,
        enabled_value,
    )


_FORMAT_GROUP_QUALITY = "shp-export-quality"
_FORMAT_GROUP_JPEG = "shp-export-jpeg"
_FORMAT_GROUP_PNG = "shp-export-png"
_FORMAT_GROUP_GIF = "shp-export-gif"
_FORMAT_GROUP_TIFF = "shp-export-tiff"


SHP_FRAME_EXPORT_FORMAT_PARAMETERS = (
    _parameter(
        "image_quality",
        _integer_preference(
            "imageQuality",
            QT_TRANSLATE_NOOP("PreferencesDialog", "Quality"),
            QT_TRANSLATE_NOOP("PreferencesDialog", "JPEG and WebP"),
            90,
            1,
            100,
            reset_group=_FORMAT_GROUP_QUALITY,
            tooltip=QT_TRANSLATE_NOOP(
                "PreferencesDialog",
                "Set lossy image quality for JPEG and WebP; higher values preserve more detail and may increase file size.",
            ),
        ),
        ("jpg", "webp"),
        QT_TRANSLATE_NOOP("ShpFrameExportDialog", "Quality"),
        suffix="%",
    ),
    _parameter(
        "jpeg_suffix",
        _choice_preference(
            "jpegSuffix",
            QT_TRANSLATE_NOOP("PreferencesDialog", "Output extension"),
            QT_TRANSLATE_NOOP("PreferencesDialog", "JPEG"),
            "jpg",
            tuple((f".{suffix}", suffix) for suffix in ("jpg", "jpeg", "jfif")),
            reset_group=_FORMAT_GROUP_JPEG,
            tooltip=QT_TRANSLATE_NOOP(
                "PreferencesDialog",
                "Choose the filename extension used for JPEG output.",
            ),
        ),
        ("jpg",),
        QT_TRANSLATE_NOOP("ShpFrameExportDialog", "Output extension"),
    ),
    _parameter(
        "png_compression",
        _integer_preference(
            "pngCompression",
            QT_TRANSLATE_NOOP("PreferencesDialog", "Compression level"),
            QT_TRANSLATE_NOOP("PreferencesDialog", "PNG"),
            75,
            0,
            100,
            reset_group=_FORMAT_GROUP_PNG,
            tooltip=QT_TRANSLATE_NOOP(
                "PreferencesDialog",
                "Set PNG compression effort. This changes file size and encoding speed, not image quality.",
            ),
        ),
        ("png",),
        QT_TRANSLATE_NOOP("ShpFrameExportDialog", "Compression"),
    ),
    _parameter(
        "gif_colors",
        _integer_preference(
            "gifColors",
            QT_TRANSLATE_NOOP("PreferencesDialog", "Maximum color count"),
            QT_TRANSLATE_NOOP("PreferencesDialog", "GIF"),
            256,
            2,
            256,
            reset_group=_FORMAT_GROUP_GIF,
            tooltip=QT_TRANSLATE_NOOP(
                "PreferencesDialog",
                "Higher color limits can preserve more color variation but may enlarge the GIF palette data. Actual file size also depends on frame content.",
            ),
        ),
        ("gif",),
        QT_TRANSLATE_NOOP("ShpFrameExportDialog", "Maximum colors"),
    ),
    _parameter(
        "tiff_compression",
        _choice_preference(
            "tiffCompression",
            QT_TRANSLATE_NOOP("PreferencesDialog", "Compression method"),
            QT_TRANSLATE_NOOP("PreferencesDialog", "TIFF"),
            1,
            (
                (QT_TRANSLATE_NOOP("PreferencesDialog", "None"), 0),
                (QT_TRANSLATE_NOOP("PreferencesDialog", "LZW (lossless)"), 1),
                (
                    QT_TRANSLATE_NOOP("PreferencesDialog", "PackBits RLE (lossless)"),
                    2,
                ),
            ),
            reset_group=_FORMAT_GROUP_TIFF,
            tooltip=QT_TRANSLATE_NOOP(
                "PreferencesDialog",
                "Choose no compression, LZW, or PackBits lossless compression for TIFF output. Compression may reduce file size at the cost of more encoding work; results depend on image content.",
            ),
        ),
        ("tif",),
        QT_TRANSLATE_NOOP("ShpFrameExportDialog", "TIFF compression"),
    ),
    _parameter(
        "tiff_suffix",
        _choice_preference(
            "tiffSuffix",
            QT_TRANSLATE_NOOP("PreferencesDialog", "Output extension"),
            QT_TRANSLATE_NOOP("PreferencesDialog", "TIFF"),
            "tif",
            tuple((f".{suffix}", suffix) for suffix in ("tif", "tiff")),
            reset_group=_FORMAT_GROUP_TIFF,
            tooltip=QT_TRANSLATE_NOOP(
                "PreferencesDialog",
                "Choose the filename extension used for TIFF output.",
            ),
        ),
        ("tif",),
        QT_TRANSLATE_NOOP("ShpFrameExportDialog", "Output extension"),
    ),
)

SHP_FRAME_EXPORT_FORMAT_DEFAULTS = {
    spec.setting_name: spec.preference.default
    for spec in SHP_FRAME_EXPORT_FORMAT_PARAMETERS
}
SHP_FRAME_EXPORT_FORMAT_PREFERENCES = tuple(
    spec.preference for spec in SHP_FRAME_EXPORT_FORMAT_PARAMETERS
)


_OUTPUT_RESET_GROUP = "shp-export-output"
_PREVIEW_APPEARANCE_RESET_GROUP = "shp-export-preview-appearance"
_PREVIEW_BEHAVIOR_RESET_GROUP = "shp-export-preview-behavior"

SHP_FRAME_EXPORT_OTHER_PREFERENCES = (
    UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREFERENCE_PREFIX + "outputDirectory",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Default output folder"),
        _PAGE,
        QT_TRANSLATE_NOOP("PreferencesDialog", "Output"),
        "",
        "directory",
        str,
        reset_group=_OUTPUT_RESET_GROUP,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose the default folder for exported SHP frames. Leave blank to use the application default output folder.",
        ),
    ),
    UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREFERENCE_PREFIX + "separator",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Frame number separator"),
        _PAGE,
        QT_TRANSLATE_NOOP("PreferencesDialog", "Output"),
        "_",
        "text",
        str,
        reset_group=_OUTPUT_RESET_GROUP,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Set the default text placed between the filename and exported frame number.",
        ),
    ),
    _choice_preference(
        "imageFormat",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Image format"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Output"),
        "png",
        (
            (QT_TRANSLATE_NOOP("PreferencesDialog", "PNG"), "png"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "BMP"), "bmp"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "JPEG"), "jpg"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "WebP"), "webp"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "GIF"), "gif"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "TIFF"), "tif"),
        ),
        reset_group=_OUTPUT_RESET_GROUP,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose the image format used for exported SHP frames.",
        ),
    ),
    _choice_preference(
        "numbering",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Frame numbering"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Output"),
        "minimum-four",
        (
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Minimum width"), "minimum-four"),
            (QT_TRANSLATE_NOOP("PreferencesDialog", "Fit frame count"), "fit"),
        ),
        reset_group=_OUTPUT_RESET_GROUP,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Choose whether frame numbers use a minimum digit width or match the highest exported frame number.",
        ),
    ),
    _integer_preference(
        "minimumFrameDigits",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Minimum frame number digits"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Output"),
        DEFAULT_MINIMUM_FRAME_DIGITS,
        1,
        MAX_MINIMUM_FRAME_DIGITS,
        reset_group=_OUTPUT_RESET_GROUP,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Set the minimum digits used when minimum-width frame numbering is selected.",
        ),
    ),
    _boolean_preference(
        "createSubfolder",
        QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Create a subfolder named after the SHP file",
        ),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Output"),
        True,
        reset_group=_OUTPUT_RESET_GROUP,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Place exported frames in a subfolder named after the source SHP file.",
        ),
    ),
    _boolean_preference(
        "overwrite",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Overwrite existing output files"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Output"),
        False,
        reset_group=_OUTPUT_RESET_GROUP,
        tooltip=QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Replace existing files when an exported frame has the same filename.",
        ),
    ),
    UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREVIEW_PREFERENCE_PREFIX + "background/mode",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Export preview background"),
        _PAGE,
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        "checkerboard",
        "choice",
        str,
        tuple(
            PreferenceChoice(label, value)
            for label, value in (
                (QT_TRANSLATE_NOOP("PreferencesDialog", "Checkerboard"), "checkerboard"),
                (QT_TRANSLATE_NOOP("PreferencesDialog", "Dark"), "dark"),
                (QT_TRANSLATE_NOOP("PreferencesDialog", "Light"), "light"),
                (QT_TRANSLATE_NOOP("PreferencesDialog", "Green"), "green"),
                (QT_TRANSLATE_NOOP("PreferencesDialog", "Custom"), "custom"),
            )
        ),
        reset_group=_PREVIEW_APPEARANCE_RESET_GROUP,
    ),
    UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREVIEW_PREFERENCE_PREFIX + "background/customColor",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Export preview background color"),
        _PAGE,
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        "#00a000",
        "color",
        str,
        reset_group=_PREVIEW_APPEARANCE_RESET_GROUP,
    ),
    UserPreferenceDefinition(
        SHP_FRAME_EXPORT_PREVIEW_PREFERENCE_PREFIX + "shpShadowColor",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Export preview SHP shadow color"),
        _PAGE,
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        DEFAULT_SHP_SHADOW_COLOR,
        "color",
        str,
        reset_group=_PREVIEW_APPEARANCE_RESET_GROUP,
    ),
    _boolean_preference(
        "preview/showAssetBoundaries",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Show asset boundaries in export preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        False,
        reset_group=_PREVIEW_APPEARANCE_RESET_GROUP,
    ),
    _boolean_preference(
        "preview/transparentIndexIsTransparent",
        QT_TRANSLATE_NOOP(
            "PreferencesDialog",
            "Treat transparent palette index as transparent in export preview",
        ),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        False,
        reset_group=_PREVIEW_APPEARANCE_RESET_GROUP,
    ),
    _boolean_preference(
        "preview/paletteUseCategories",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Group export preview palette candidates by use"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview appearance"),
        False,
        reset_group=_PREVIEW_APPEARANCE_RESET_GROUP,
    ),
    _boolean_preference(
        "preview/autoPlay/shp_animations",
        QT_TRANSLATE_NOOP("PreferencesDialog", "Auto-play SHP animations in export preview"),
        QT_TRANSLATE_NOOP("PreferencesDialog", "Preview behavior"),
        False,
        reset_group=_PREVIEW_BEHAVIOR_RESET_GROUP,
    ),
)

SHP_FRAME_EXPORT_PREFERENCES = (
    *SHP_FRAME_EXPORT_OTHER_PREFERENCES[:7],
    *SHP_FRAME_EXPORT_FORMAT_PREFERENCES,
    *SHP_FRAME_EXPORT_OTHER_PREFERENCES[7:],
)


_DIALOG_OPTION_TRANSLATIONS = (
    QT_TRANSLATE_NOOP("ShpFrameExportDialog", "None"),
    QT_TRANSLATE_NOOP("ShpFrameExportDialog", "LZW (lossless)"),
    QT_TRANSLATE_NOOP("ShpFrameExportDialog", "PackBits RLE (lossless)"),
)
