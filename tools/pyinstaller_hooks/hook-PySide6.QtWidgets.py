from pathlib import Path

import PySide6
from PyInstaller.utils.hooks.qt import add_qt6_dependencies


hiddenimports, binaries, datas = add_qt6_dependencies(__file__)
binaries = [
    (source, destination)
    for source, destination in binaries
    if (
        Path(source).name.casefold() == "qmodernwindowsstyle.dll"
        and Path(source).parent.name.casefold() == "styles"
    )
]

# PyInstaller cannot infer dynamically loaded plugins from SVG file paths.
qt_plugins_root = Path(PySide6.__file__).resolve().parent / "plugins"
svg_plugins = (
    (qt_plugins_root / "imageformats" / "qsvg.dll", "imageformats"),
    (qt_plugins_root / "iconengines" / "qsvgicon.dll", "iconengines"),
)
for plugin_path, plugin_directory in svg_plugins:
    if plugin_path.is_file():
        binaries.append(
            (str(plugin_path), f"PySide6/plugins/{plugin_directory}")
        )
