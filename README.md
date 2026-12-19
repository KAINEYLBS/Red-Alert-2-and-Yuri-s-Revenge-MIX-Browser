# RA2AYRMB

**Red Alert 2 and Yuri's Revenge MIX Browser** is a desktop application for browsing and managing Westwood MIX archives, local folders, and ordinary game files. It supports MIX archive editing, recursive search, game-asset previews, SHP frame export, and desktop, CLI, and local MCP workflows.

[Latest Windows release](https://github.com/KAINEYLBS/Red-Alert-2-and-Yuri-s-Revenge-MIX-Browser/releases/latest) · [简体中文](README.zh-CN.md)

Version: **1.3.0b0** · Interface languages: English and Simplified Chinese

## Windows Executable Release

The packaged Windows executable is supported on **Windows 10 version 1809 or later**. This minimum follows the [Qt 6.11 supported platforms](https://doc.qt.io/qt-6.11/supported-platforms.html) used by the release build. Game files are not included. Select an existing RA2/YR game directory in **Edit > Preferences > Palette Sources** to use its palettes and art rules for previews. The game directory is stored as a setting; its contents are read in place.

## Project Homepages

- [GitHub](https://github.com/KAINEYLBS/Red-Alert-2-and-Yuri-s-Revenge-MIX-Browser) — Primary (includes releases)
- [Gitee](https://gitee.com/KAINEYLBS/Red-Alert-2-and-Yuri-s-Revenge-MIX-Browser) — Irregularly synchronized
- [CNBlogs](https://www.cnblogs.com/KAINEYLB/articles/23941854/RA2AYR) — Navigation page

## Features

- Browse folders, MIX archives (including `.mix`, `.mmx`, and `.yro` containers), and nested MIX archives.
- Create and save MIX archives; add, extract, replace, copy, rename, and delete entries.
- Search recursively from a folder or archive root, with regular-expression matching and relative-path results.
- Preview supported text, image, SHP animation, VXL/HVA model, palette, XCC name-database, WAV audio, and Bink video content. Recognized images are detected by content, so they can be previewed even when their file extension is misleading.
- Browse SHP animations by Art- or Rules-defined segments, with frame ranges, facing presets, linked animation timing details, optional exclusion of frames without image data, and playback that follows each segment's game timing and loop rules.
- Export SHP frames to PNG, BMP, JPEG, animated WebP or GIF, and multi-page TIFF, with frame selection, paired-shadow merging, shadow tinting, output-extension choices, and format settings.
- Use the bundled XCC name list and optionally download the CnCNet community MIX name database.
- Choose palettes automatically from archive contents, INI rules, user-defined rules, and an optional RA2/YR game directory, including theater variants and Art-to-Art references.
- Use the desktop interface, JSON CLI, or local stdio MCP server.
- Configure application log categories and open the log folder from Preferences.
- Optionally register Windows Explorer context-menu commands and file handlers for `.mix`, `.mmx`, and `.yro` containers for the current user.

## Preview Support

The desktop app's **Help > Preview Support...** dialog lists these formats and limits:

| Category | Formats |
| --- | --- |
| Text documents | `.bat`, `.cfg`, `.csv`, `.glsl`, `.htm`, `.html`, `.ini`, `.json`, `.lcf`, `.log`, `.map`, `.md`, `.mpr`, `.txt`, `.xml`, `.yrm` |
| SHP animations | `.shp`, `.shp-ts` |
| PCX images | `.pcx`, `.mmp`* |
| Common images | `.bmp`, `.gif`, `.jfif`, `.jpeg`, `.jpg`, `.png`, `.tif`, `.tiff`, `.webp` |
| Palettes | `.pal` |
| Voxel models | `.vxl`, `.hva` |
| XCC name data | `.dat` |
| Audio | `.wav` |
| Video | `.bik`, `.bk2`, `.bink` |
| Browsable MIX containers | `.mix`, `.mmx`, `.yro` |

`*` An `.mmp` file is previewed as PCX only when its contents have a valid PCX signature. `.dat` preview is limited to recognized XCC MIX name databases. PAL previews accept Westwood raw, JASC, and RIFF palettes. Selecting a VXL previews its static geometry. Selecting an HVA previews the same-name VXL with the HVA poses from the same MIX or folder; HVA frames can be selected manually. An HVA without a valid pair cannot be previewed. Directories and MIX containers are browsed rather than previewed as documents. Supported common images are detected by content, so an image can still be previewed when its file extension is misleading.

Preview limits: text entries are truncated at 2 MiB; DAT entries larger than 64 MiB are not previewed; SHP, PCX, and common image previews are limited to 33,554,432 decoded pixels; SHP, PCX, common image, and VXL entries larger than 64 MiB are not previewed; HVA entries larger than 16 MiB or with more than 1,024 frames are not applied; WAV and Bink entries larger than 128 MiB are not previewed.

Files and archive entries that are not supported by the built-in preview can still be opened directly with the system default application.

### VLC Playback Startup on Windows

Audio and video previews use VLC. First playback may take longer while VLC initializes the media pipeline. Windows Defender real-time protection may scan VLC runtime files on first access; during a scan, the application can appear temporarily unresponsive. NVIDIA Instant Replay may also monitor VLC playback and cause a similar delay, usually less noticeably. These are possible system-side contributors, not a confirmed explanation for every delay; startup delays are typically most noticeable on first use.

## User Data

The portable `user-data` folder beside the executable contains user-specific application data:

- `RA2AYRMB.ini`: preferences and startup choices.
- `user-palettes/`: imported PAL files and custom palette rules.
- `name-sources/community/`: the optional downloaded community database.
- `system-integration/default-app-samples/`: persistent samples used by Windows default-app selection.
- `cache/palette-catalog/`: generated palette and art-rule cache for the configured game directory; it can be deleted and rebuilt.

For later updates, copy the entire `user-data/` folder beside the new executable. Windows Explorer registrations are stored separately in the current user's registry; re-register them in **Preferences > System Integration** if the executable's location changes.

If the in-app community database download fails, click the hyperlink next to the download button to get `global_mix_database.dat.zip`. Copy it to `user-data/name-sources/community/global_mix_database.dat.zip` beside the executable, creating the folders if needed, then restart RA2AYRMB.

## Run From Source

Requirements: Python 3.10 or newer. On Windows, create the project environment and install the application:

```powershell
py -3.10 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -e .
```

Launch the desktop application with:

```powershell
run.bat
```

## Build for Windows

If `temp\runtime\vlc` is still missing, prepare the VLC runtime once:

```powershell
tools\prepare_vlc_runtime.bat
```

Then install PyInstaller into the project environment and run the packaging script:

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller
package.bat
```

The onedir build is created at `temp/build/dist/RA2AYRMB/RA2AYRMB.exe`. Settings, imported palettes, and the optional community database are stored under `temp/build/dist/RA2AYRMB/user-data/`.

## CLI

The CLI writes structured JSON for successful operations and stable error objects to stderr. Exit codes are `0` for success, `1` for an operation or I/O failure, and `2` for invalid input or an unsupported operation. See [CLI and MCP documentation](docs/cli_mcp.md) for the complete command reference.

```powershell
.venv\Scripts\python.exe -m mix_browser.cli --help
.venv\Scripts\python.exe -m mix_browser.cli archive inspect "C:\Games\RA2\ra2.mix"
.venv\Scripts\python.exe -m mix_browser.cli search "C:\Games\RA2" "^unit.*\.shp$" --regex
.venv\Scripts\python.exe -m mix_browser.cli preview .\asset.shp --game-directory "C:\Games\RA2" --output .\asset.png
.venv\Scripts\python.exe -m mix_browser.cli export-shp-frames .\asset.shp .\exports --game-directory "C:\Games\RA2" --exclude-frames 3,7-9 --format png
.venv\Scripts\python.exe -m mix_browser.cli name-source download-community
```

## Developer Mode

To show developer tools in the Windows executable, run `RA2AYRMB.exe --developer-mode` from Command Prompt or PowerShell. From a source checkout, use `run-developer.bat`. Developer mode includes an Art-to-Art reference checker.

## MCP

RA2AYRMB provides an MCP server over local stdio; it does not open a network listener. The server exposes archive and directory operations, search, previews, SHP frame export, and Windows shell-integration tools. Configure your MCP client to launch:

```text
Command: C:\path\to\RA2AYRMB\.venv\Scripts\python.exe
Arguments: -m mix_browser.mcp_server
Working directory: C:\path\to\RA2AYRMB
```

See [CLI and MCP documentation](docs/cli_mcp.md) for the available tools and client setup details.

## Documentation

- [Preview and palette reference](docs/mix_browser_previews.md)
- [CLI and MCP reference](docs/cli_mcp.md)
- [MIX name data sources](docs/mix_name_data_sources.md)
- [Licensing details](docs/licensing.md)
- [Third-party notices](THIRD_PARTY_NOTICES.md)

## License

Project-authored source, documentation, and original assets are licensed under [GPL-3.0-or-later](LICENSE). The Windows executable package is distributed under GPL-3.0 and contains third-party components under their own licenses.

Earlier releases retain the licenses under which they were distributed; rights already granted are not revoked. See [licensing details](docs/licensing.md) and [third-party notices](THIRD_PARTY_NOTICES.md) for component scopes, license texts, and source offers.
