from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from mix_browser.app.api import MixBrowserApplication
from mix_browser.features.archive.name_catalog import (
    DEFAULT_MIX_NAME_GAME,
    MIX_NAME_GAME_KEYS,
)
from mix_browser.features.browser.asset_preview import DEFAULT_SHP_SHADOW_COLOR
from mix_browser.features.browser.shp_frame_export import (
    DEFAULT_MINIMUM_FRAME_DIGITS,
    MAX_MINIMUM_FRAME_DIGITS,
    ShpFrameExportOptions,
    SUPPORTED_SHP_FRAME_IMAGE_FORMATS,
    parse_frame_exclusion_ranges,
)
from mix_browser.shared.application_errors import ApplicationApiError


_USAGE_ERROR_CODES = frozenset(
    {
        "invalid_input",
        "invalid_output",
        "invalid_regex",
        "invalid_mix",
        "invalid_nested_mix",
        "invalid_entry",
        "not_found",
        "not_directory",
        "entry_not_found",
        "entry_exists",
        "output_exists",
        "output_required",
        "unsupported_format",
        "palette_unavailable",
        "invalid_palette_library",
        "unsupported_root",
        "unsupported_platform",
    }
)


def _entry_id(value: str) -> int:
    try:
        parsed = int(value, 16 if value.casefold().startswith("0x") else 10)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("entry ID must be decimal or 0x-prefixed hexadecimal") from exc
    if not 0 <= parsed <= 0xFFFFFFFF:
        raise argparse.ArgumentTypeError("entry ID must fit in an unsigned 32-bit integer")
    return parsed


# @arch mix-browser.cli-parser utility | en: Defines the structured command-line contract | zh: 定义结构化命令行接口
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mix-browser-cli")
    parser.add_argument(
        "--game",
        choices=MIX_NAME_GAME_KEYS,
        default=DEFAULT_MIX_NAME_GAME,
        help="Select the game name database for MIX name inference",
    )
    parser.add_argument("--no-xcc-names", action="store_true", help="Disable the bundled XCC name source")
    community_names = parser.add_mutually_exclusive_group()
    community_names.add_argument(
        "--community-names",
        dest="community_names_enabled",
        action="store_true",
        help="Enable the downloaded community name source",
    )
    community_names.add_argument(
        "--no-community-names",
        dest="community_names_enabled",
        action="store_false",
        help="Disable the downloaded community name source",
    )
    parser.set_defaults(community_names_enabled=False)
    commands = parser.add_subparsers(dest="command", required=True)

    name_source_parser = commands.add_parser(
        "name-source",
        help="Manage optional MIX name databases",
    )
    name_source_commands = name_source_parser.add_subparsers(
        dest="name_source_command",
        required=True,
    )
    name_source_commands.add_parser(
        "download-community",
        help="Download the optional CnCNet community name database",
    )

    directory_parser = commands.add_parser("directory", help="List filesystem directories")
    directory_commands = directory_parser.add_subparsers(dest="directory_command", required=True)
    directory_list = directory_commands.add_parser("list", help="List one directory level")
    directory_list.add_argument("path", type=Path)
    directory_add = directory_commands.add_parser("add", help="Copy files into a directory")
    directory_add.add_argument("path", type=Path)
    directory_add.add_argument("sources", nargs="+", type=Path)
    directory_add.add_argument("--overwrite", action="store_true", help="Replace files with matching names")
    directory_create = directory_commands.add_parser("create", help="Create one directory")
    directory_create.add_argument("path", type=Path)
    directory_create.add_argument("name")
    directory_file_create = directory_commands.add_parser("file-create", help="Create one empty file")
    directory_file_create.add_argument("path", type=Path)
    directory_file_create.add_argument("name")
    directory_rename = directory_commands.add_parser("rename", help="Rename one filesystem item")
    directory_rename.add_argument("path", type=Path)
    directory_rename.add_argument("name")
    directory_delete = directory_commands.add_parser("delete", help="Delete filesystem items")
    directory_delete.add_argument("paths", nargs="+", type=Path)
    directory_transfer = directory_commands.add_parser("transfer", help="Copy or move items into a directory")
    directory_transfer.add_argument("destination", type=Path)
    directory_transfer.add_argument("sources", nargs="+", type=Path)
    directory_transfer.add_argument("--move", action="store_true", help="Move instead of copy")
    directory_transfer.add_argument("--overwrite", action="store_true", help="Replace matching destination items")
    directory_extract_archives = directory_commands.add_parser(
        "extract-mix-archives",
        help="Extract recognized container archives into same-name folders",
    )
    directory_extract_archives.add_argument("path", type=Path)
    directory_extract_archives.add_argument("archives", nargs="+", type=Path)

    archive_parser = commands.add_parser("archive", help="Inspect and modify MIX archives")
    archive_commands = archive_parser.add_subparsers(dest="archive_command", required=True)
    archive_create = archive_commands.add_parser("create", help="Create an empty MIX archive")
    archive_create.add_argument("path", type=Path)
    archive_create.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace an existing output path",
    )
    archive_create_files = archive_commands.add_parser(
        "create-from-files",
        help="Create a MIX archive from selected files (copy by default)",
    )
    archive_create_files.add_argument("path", type=Path)
    archive_create_files.add_argument("sources", nargs="+", type=Path)
    archive_create_files.add_argument("--overwrite", action="store_true", help="Replace an existing output path")
    archive_create_files.add_argument(
        "--item-names",
        nargs="+",
        help="MIX item names corresponding to sources in order (defaults to source file names)",
    )
    archive_create_files.add_argument(
        "--move-sources",
        action="store_true",
        help="Remove source files after the MIX archive is created",
    )
    archive_create_entries = archive_commands.add_parser(
        "create-from-entries",
        help="Pack selected entries into a nested MIX archive",
    )
    archive_create_entries.add_argument("path", type=Path)
    archive_create_entries.add_argument("name")
    archive_create_entries.add_argument("entry_ids", nargs="+", type=_entry_id)
    archive_create_entries.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])
    archive_create_entries.add_argument("--move-entries", action="store_true", help="Remove selected entries after packing")
    archive_create_entries.add_argument("--overwrite", action="store_true", help="Replace an entry with the same name")

    archive_inspect = archive_commands.add_parser("inspect", help="List entries in a MIX archive")
    archive_inspect.add_argument("path", type=Path)
    archive_inspect.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])

    archive_extract = archive_commands.add_parser("extract", help="Extract one MIX entry")
    archive_extract.add_argument("path", type=Path)
    archive_extract.add_argument("entry_id", type=_entry_id)
    archive_extract.add_argument("output", type=Path)
    archive_extract.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])
    archive_extract_entries = archive_commands.add_parser(
        "extract-entries-to-folders",
        help="Extract selected nested containers into same-name folders",
    )
    archive_extract_entries.add_argument("path", type=Path)
    archive_extract_entries.add_argument("destination", type=Path)
    archive_extract_entries.add_argument("entry_ids", nargs="+", type=_entry_id)
    archive_extract_entries.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])

    archive_replace = archive_commands.add_parser("replace", help="Replace one MIX entry")
    archive_replace.add_argument("path", type=Path)
    archive_replace.add_argument("entry_id", type=_entry_id)
    archive_replace.add_argument("replacement", type=Path)
    archive_replace.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])

    archive_add = archive_commands.add_parser("add", help="Add files to a MIX archive")
    archive_add.add_argument("path", type=Path)
    archive_add.add_argument("sources", nargs="+", type=Path)
    archive_add.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])
    archive_add.add_argument("--overwrite", action="store_true", help="Replace entries with matching names or IDs")

    archive_edit = archive_commands.add_parser("edit", help="Delete, rename, copy, or add files in a MIX archive")
    archive_edit.add_argument("path", type=Path)
    archive_edit.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])
    archive_edit.add_argument("--remove-entry-id", action="append", type=_entry_id, default=[])
    archive_edit.add_argument("--rename", action="append", default=[], metavar="ID=NAME")
    archive_edit.add_argument("--source-archive", type=Path)
    archive_edit.add_argument("--source-parent-entry-id", action="append", type=_entry_id, default=[])
    archive_edit.add_argument("--copy-entry-id", action="append", type=_entry_id, default=[])
    archive_edit.add_argument("--add-file", action="append", type=Path, default=[])
    archive_edit.add_argument("--overwrite-added-files", action="store_true")

    search_parser = commands.add_parser("search", help="Search a directory tree or MIX archive")
    search_parser.add_argument("root", type=Path)
    search_parser.add_argument("query")
    search_parser.add_argument("--regex", action="store_true", help="Interpret the query as a regular expression")
    search_parser.add_argument("--max-results", type=int, default=1000)
    search_parser.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])

    type_parser = commands.add_parser("type", help="Detect a file's content type")
    type_parser.add_argument("path", type=Path)

    preview_parser = commands.add_parser("preview", help="Preview a file or MIX entry")
    preview_parser.add_argument("path", type=Path)
    preview_parser.add_argument("--entry-id", type=_entry_id)
    preview_parser.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])
    preview_parser.add_argument("--game-directory", type=Path)
    preview_parser.add_argument(
        "--palette-theater",
        choices=("auto", "tem", "sno", "urb", "des", "lun", "ubn"),
        default="auto",
    )
    preview_parser.add_argument("--palette-library", type=Path)
    preview_parser.add_argument("--frame-index", type=int, default=0)
    preview_parser.add_argument("--palette-index", type=int)
    preview_parser.add_argument("--encoding")
    preview_parser.add_argument("--output", type=Path, help="Output path for rendered image or media data")

    export_shp = commands.add_parser(
        "export-shp-frames",
        help="Export selected frames from a TS/RA2 SHP sprite",
    )
    export_shp.add_argument("path", type=Path)
    export_shp.add_argument("destination", type=Path)
    export_shp.add_argument("--entry-id", type=_entry_id)
    export_shp.add_argument("--parent-entry-id", action="append", type=_entry_id, default=[])
    export_shp.add_argument("--game-directory", type=Path)
    export_shp.add_argument(
        "--palette-theater",
        choices=("auto", "tem", "sno", "urb", "des", "lun", "ubn"),
        default="auto",
    )
    export_shp.add_argument("--palette-library", type=Path)
    export_shp.add_argument("--palette-index", type=int)
    export_shp.add_argument("--frame-start", type=int, default=1)
    export_shp.add_argument("--frame-end", type=int)
    export_shp.add_argument(
        "--exclude-frames",
        action="append",
        default=[],
        metavar="FRAME-LIST",
        help=(
            "frame numbers or ranges to exclude; punctuation, symbols, or "
            "whitespace may separate entries (e.g. 3,7-9 or 3、7–9)"
        ),
    )
    export_shp.add_argument(
        "--combine-shadow-frames",
        action="store_true",
        help="merge the second half of SHP frames beneath the first half",
    )
    export_shp.add_argument(
        "--exclude-empty-frames",
        action="store_true",
        help=(
            "omit SHP frames with no image data; with shadow merging, a frame "
            "is empty only when both paired frames are empty"
        ),
    )
    export_shp.add_argument(
        "--shadow-color",
        default=DEFAULT_SHP_SHADOW_COLOR,
        metavar="#RRGGBB",
        help="RGB color for SHP shadow pixels; opacity remains fixed",
    )
    export_shp.add_argument("--prefix")
    export_shp.add_argument("--separator", default="_")
    export_shp.add_argument(
        "--numbering",
        choices=("minimum-four", "fit"),
        default="minimum-four",
    )
    export_shp.add_argument(
        "--minimum-frame-digits",
        type=int,
        default=DEFAULT_MINIMUM_FRAME_DIGITS,
        metavar=f"1-{MAX_MINIMUM_FRAME_DIGITS}",
        help="Minimum frame-number width when --numbering=minimum-four (default: 4)",
    )
    export_shp.add_argument(
        "--format",
        choices=SUPPORTED_SHP_FRAME_IMAGE_FORMATS,
        default="png",
        help="PNG/BMP/JPEG: one file per frame; WebP/GIF: one animation; TIFF: one multi-page file",
    )
    export_shp.add_argument("--image-quality", type=int, default=90, metavar="1-100")
    export_shp.add_argument(
        "--animation-frame-duration-ms",
        type=int,
        default=100,
        metavar="1-10000",
        help="GIF/WebP fixed frame duration in milliseconds; GIF uses 10 ms increments",
    )
    export_shp.add_argument(
        "--play-once",
        dest="animation_loop_enabled",
        action="store_false",
        default=True,
        help="Play a GIF/WebP animation once instead of looping indefinitely",
    )
    export_shp.add_argument(
        "--animation-frame-rate",
        type=int,
        default=None,
        metavar="FPS",
        help="Finite GIF/WebP frame rate; GIF supports up to 100 FPS and WebP up to 1000 FPS",
    )
    export_shp.add_argument(
        "--animation-timing",
        choices=("auto", "fixed-duration", "frame-rate", "ra2yr"),
        default="auto",
        help="Animation timing source: fixed duration, finite FPS, or RA2/YR rules",
    )
    export_shp.add_argument(
        "--animation-game-mode",
        choices=("single-player", "multiplayer"),
        default="single-player",
        help="RA2/YR game mode used by --animation-timing=ra2yr",
    )
    export_shp.add_argument(
        "--animation-speed-level",
        type=int,
        choices=range(7),
        default=5,
        help="RA2/YR speed level used by --animation-timing=ra2yr",
    )
    export_shp.add_argument(
        "--animation-custom-speed-fps",
        type=int,
        default=60,
        metavar="FPS",
        help="Finite target FPS for single-player level 6 in RA2/YR timing mode",
    )
    export_shp.add_argument(
        "--png-compression",
        type=int,
        default=75,
        metavar="0-100",
        help="PNG compression level (0 none, 100 maximum)",
    )
    export_shp.add_argument(
        "--tiff-compression",
        type=int,
        choices=(0, 1, 2),
        default=1,
        help="TIFF compression: 0 none, 1 LZW, 2 PackBits RLE",
    )
    export_shp.add_argument("--gif-colors", type=int, default=256, metavar="2-256")
    export_shp.add_argument("--opaque-index-zero", action="store_true")
    export_shp.add_argument("--no-subfolder", action="store_true")
    export_shp.add_argument("--overwrite", action="store_true")

    integration_parser = commands.add_parser(
        "system-integration",
        help="Inspect and manage Windows Explorer integration",
    )
    integration_commands = integration_parser.add_subparsers(
        dest="integration_command",
        required=True,
    )
    integration_commands.add_parser("status", help="Show current Windows registrations")
    integration_configure = integration_commands.add_parser(
        "configure",
        help="Register or remove Windows shell integration",
    )
    for option, help_text in (
        ("--directory-context-menu", "Directory context menu registration"),
        ("--mix-context-menu", ".mix context menu registration"),
        ("--mix-new-menu", ".mix New menu registration"),
        ("--mix-file-association", ".mix file handler registration"),
        ("--file-context-mix-copy", "Create MIX and copy selected files context menu"),
        ("--file-context-mix-move", "Create MIX and move selected files context menu"),
        ("--context-menu-submenu", "Group file commands in one Explorer submenu"),
    ):
        integration_configure.add_argument(
            option,
            choices=("register", "unregister"),
            help=help_text,
        )
    integration_configure.add_argument(
        "--container-file-association",
        action="append",
        metavar="EXTENSION=register|unregister",
        help="Register or remove a container extension open handler; repeat per extension",
    )
    integration_configure.add_argument(
        "--container-context-menu",
        action="append",
        metavar="EXTENSION=register|unregister",
        help="Register or remove a container extension context menu; repeat per extension",
    )
    integration_configure.add_argument(
        "--container-extract-context-menu",
        action="append",
        metavar="EXTENSION=register|unregister",
        help="Register or remove a container extraction command; repeat per extension",
    )
    return parser


def _dispatch(application: MixBrowserApplication, arguments: argparse.Namespace) -> dict[str, object]:
    if arguments.command == "name-source":
        return application.download_community_name_database()
    if arguments.command == "directory":
        if arguments.directory_command == "create":
            return application.create_directory(arguments.path, arguments.name)
        if arguments.directory_command == "file-create":
            return application.create_file(arguments.path, arguments.name)
        if arguments.directory_command == "rename":
            return application.rename_directory_entry(arguments.path, arguments.name)
        if arguments.directory_command == "delete":
            return application.delete_directory_entries(tuple(arguments.paths))
        if arguments.directory_command == "transfer":
            return application.transfer_directory_entries(
                arguments.destination,
                tuple(arguments.sources),
                move=arguments.move,
                overwrite=arguments.overwrite,
            )
        if arguments.directory_command == "extract-mix-archives":
            return application.extract_mix_archives_to_folders(
                tuple(arguments.archives),
                arguments.path,
            )
        if arguments.directory_command == "add":
            return application.add_files_to_directory(
                arguments.path,
                tuple(arguments.sources),
                overwrite=arguments.overwrite,
            )
        return application.list_directory(arguments.path)
    if arguments.command == "archive":
        if arguments.archive_command == "create":
            return application.create_empty_mix(
                arguments.path,
                overwrite=arguments.overwrite,
            )
        if arguments.archive_command == "create-from-files":
            return application.create_mix_from_files(
                arguments.path,
                tuple(arguments.sources),
                item_names=tuple(arguments.item_names) if arguments.item_names else None,
                move_sources=arguments.move_sources,
                overwrite=arguments.overwrite,
            )
        if arguments.archive_command == "create-from-entries":
            return application.create_mix_from_archive_entries(
                arguments.path,
                arguments.name,
                tuple(arguments.entry_ids),
                parent_entry_ids=tuple(arguments.parent_entry_id),
                move_entries=arguments.move_entries,
                overwrite=arguments.overwrite,
            )
        if arguments.archive_command == "inspect":
            return application.inspect_mix(
                arguments.path,
                parent_entry_ids=tuple(arguments.parent_entry_id),
            )
        if arguments.archive_command == "extract":
            return application.extract_mix_entry(
                arguments.path,
                arguments.entry_id,
                arguments.output,
                parent_entry_ids=tuple(arguments.parent_entry_id),
            )
        if arguments.archive_command == "extract-entries-to-folders":
            return application.extract_nested_mix_entries_to_folders(
                arguments.path,
                tuple(arguments.entry_ids),
                arguments.destination,
                parent_entry_ids=tuple(arguments.parent_entry_id),
            )
        if arguments.archive_command == "add":
            return application.add_files_to_mix(
                arguments.path,
                tuple(arguments.sources),
                parent_entry_ids=tuple(arguments.parent_entry_id),
                overwrite=arguments.overwrite,
            )
        if arguments.archive_command == "edit":
            rename_entries: dict[int, str] = {}
            for value in arguments.rename:
                raw_id, separator, name = value.partition("=")
                if not separator or not name:
                    raise ApplicationApiError("invalid_input", "Rename values must use ID=NAME format.")
                try:
                    entry_id = _entry_id(raw_id)
                except argparse.ArgumentTypeError as exc:
                    raise ApplicationApiError("invalid_input", str(exc)) from exc
                rename_entries[entry_id] = name
            return application.edit_mix_entries(
                arguments.path,
                parent_entry_ids=tuple(arguments.parent_entry_id),
                remove_entry_ids=tuple(arguments.remove_entry_id),
                rename_entries=rename_entries,
                source_archive_path=arguments.source_archive,
                source_parent_entry_ids=tuple(arguments.source_parent_entry_id),
                copy_entry_ids=tuple(arguments.copy_entry_id),
                add_file_paths=tuple(arguments.add_file),
                overwrite_added_files=arguments.overwrite_added_files,
            )
        return application.replace_mix_entry(
            arguments.path,
            arguments.entry_id,
            arguments.replacement,
            parent_entry_ids=tuple(arguments.parent_entry_id),
        )
    if arguments.command == "search":
        return application.search(
            arguments.root,
            arguments.query,
            regular_expression=arguments.regex,
            parent_entry_ids=tuple(arguments.parent_entry_id),
            max_results=arguments.max_results,
        )
    if arguments.command == "preview":
        palette_library = _read_palette_library(arguments.palette_library)
        return application.preview(
            arguments.path,
            entry_id=arguments.entry_id,
            parent_entry_ids=tuple(arguments.parent_entry_id),
            game_directory=arguments.game_directory,
            palette_theater=arguments.palette_theater,
            palette_library=palette_library,
            frame_index=arguments.frame_index,
            palette_index=arguments.palette_index,
            encoding=arguments.encoding,
        )
    if arguments.command == "export-shp-frames":
        palette_library = _read_palette_library(arguments.palette_library)
        excluded_ranges = tuple(
            item
            for value in arguments.exclude_frames
            for item in parse_frame_exclusion_ranges(value)
        )
        options = ShpFrameExportOptions(
            destination_directory=arguments.destination,
            frame_start=arguments.frame_start,
            frame_end=arguments.frame_end,
            excluded_frame_ranges=excluded_ranges,
            filename_prefix=arguments.prefix,
            separator=arguments.separator,
            numbering=arguments.numbering,
            minimum_frame_digits=arguments.minimum_frame_digits,
            image_format=arguments.format,
            image_quality=arguments.image_quality,
            animation_frame_duration_ms=arguments.animation_frame_duration_ms,
            animation_loop_enabled=arguments.animation_loop_enabled,
            animation_frame_rate=arguments.animation_frame_rate,
            animation_timing_mode=arguments.animation_timing,
            animation_game_mode=arguments.animation_game_mode,
            animation_speed_level=arguments.animation_speed_level,
            animation_custom_speed_fps=arguments.animation_custom_speed_fps,
            png_compression=arguments.png_compression,
            tiff_compression=arguments.tiff_compression,
            gif_colors=arguments.gif_colors,
            create_subfolder=not arguments.no_subfolder,
            transparent_index=not arguments.opaque_index_zero,
            combine_shadow_frames=arguments.combine_shadow_frames,
            exclude_empty_frames=arguments.exclude_empty_frames,
            shadow_color=arguments.shadow_color,
            overwrite=arguments.overwrite,
        )
        return application.export_shp_frames_from_source(
            arguments.path,
            options,
            entry_id=arguments.entry_id,
            parent_entry_ids=tuple(arguments.parent_entry_id),
            game_directory=arguments.game_directory,
            palette_theater=arguments.palette_theater,
            palette_library=palette_library,
            palette_index=arguments.palette_index,
            name_game=arguments.game,
        )
    if arguments.command == "system-integration":
        if arguments.integration_command == "status":
            return application.get_system_integration_state()
        return application.configure_system_integration(
            directory_context_menu=_registration_choice(
                arguments.directory_context_menu
            ),
            mix_context_menu=_registration_choice(arguments.mix_context_menu),
            mix_new_menu=_registration_choice(arguments.mix_new_menu),
            mix_file_association=_registration_choice(
                arguments.mix_file_association
            ),
            container_file_associations=_container_registration_choices(
                arguments.container_file_association
            ),
            container_file_context_menus=_container_registration_choices(
                arguments.container_context_menu
            ),
            file_context_mix_copy=_registration_choice(
                arguments.file_context_mix_copy
            ),
            file_context_mix_move=_registration_choice(
                arguments.file_context_mix_move
            ),
            container_file_extract_context_menus=_container_registration_choices(
                arguments.container_extract_context_menu
            ),
            context_menu_submenu=_registration_choice(
                arguments.context_menu_submenu
            ),
        )
    return application.detect_file_type(arguments.path)


def _registration_choice(value: str | None) -> bool | None:
    if value is None:
        return None
    return value == "register"


def _read_palette_library(
    path: Path | None,
) -> tuple[tuple[Path, str], ...]:
    if path is None:
        return ()
    try:
        raw_rules = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw_rules, list):
            raise ValueError("Palette library JSON must contain a list.")
        return tuple(
            (Path(item["path"]), str(item.get("asset_pattern", "")))
            for item in raw_rules
        )
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ApplicationApiError("invalid_palette_library", str(exc)) from exc


def _container_registration_choices(
    values: list[str] | None,
) -> dict[str, bool] | None:
    if values is None:
        return None
    choices: dict[str, bool] = {}
    for value in values:
        extension, separator, choice = value.partition("=")
        extension = extension.casefold()
        if not separator or not extension.startswith(".") or choice not in {
            "register",
            "unregister",
        }:
            raise ApplicationApiError(
                "invalid_input",
                "Container integration values must use EXTENSION=register|unregister.",
            )
        choices[extension] = choice == "register"
    return choices


# @arch mix-browser.cli entrypoint | en: Runs automation-friendly RA2AYRMB commands | zh: 执行适用于自动化的 RA2AYRMB 命令
def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    application = MixBrowserApplication(
        xcc_names_enabled=not arguments.no_xcc_names,
        community_names_enabled=arguments.community_names_enabled,
        mix_name_game=arguments.game,
    )
    try:
        result = _dispatch(application, arguments)
        output_path = arguments.output if arguments.command == "preview" else None
        if isinstance(result.get("image_png"), bytes):
            if output_path is None:
                raise ApplicationApiError(
                    "output_required",
                    "Rendered image previews require --output so the PNG can be saved.",
                )
            _write_binary_output(output_path, result["image_png"])
            result = dict(result)
            result.pop("image_png", None)
            result["output_path"] = str(output_path.resolve())
        elif isinstance(result.get("media_data"), bytes):
            if output_path is None:
                raise ApplicationApiError(
                    "output_required",
                    "Audio and video previews require --output so the source data can be saved.",
                )
            _write_binary_output(output_path, result["media_data"])
            result = dict(result)
            result.pop("media_data", None)
            result["output_path"] = str(output_path.resolve())
    except ApplicationApiError as exc:
        _write_error(exc.code, exc.message)
        return 2 if exc.code in _USAGE_ERROR_CODES else 1
    except FileExistsError as exc:
        _write_error("output_exists", str(exc))
        return 2
    except OSError as exc:
        _write_error("io_error", str(exc))
        return 1
    except ValueError as exc:
        _write_error("invalid_input", str(exc))
        return 2
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


def _write_error(code: str, message: str) -> None:
    json.dump({"error": {"code": code, "message": message}}, sys.stderr, ensure_ascii=False)
    sys.stderr.write("\n")


def _write_binary_output(path: Path, data: bytes) -> None:
    output = path.expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with output.open("xb") as destination:
            created = True
            destination.write(data)
    except Exception:
        if created:
            output.unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
