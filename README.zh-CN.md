# RA2AYRMB

**Red Alert 2 and Yuri's Revenge MIX Browser** 是一款桌面应用，用于浏览和管理 Westwood MIX 归档、本地文件夹及普通游戏文件。它支持 MIX 归档编辑、递归搜索、游戏资源预览和 SHP 帧导出，并提供桌面界面、CLI 和本地 MCP 工作流。

[最新版 Windows 可执行版](https://github.com/KAINEYLBS/Red-Alert-2-and-Yuri-s-Revenge-MIX-Browser/releases/latest) · [English](README.md)

版本：**1.3.0b0** · 界面语言：英语、简体中文

## Windows 可执行版

Windows 可执行版支持 **Windows 10 版本 1809 或更高版本**。该最低版本依据发行版使用的 [Qt 6.11 官方平台支持列表](https://doc.qt.io/qt-6.11/supported-platforms.html)。程序不附带游戏文件。在 **编辑 > 首选项 > 色盘来源** 中选择现有 RA2/YR 游戏目录，可在预览时使用其中的色盘和 Art 规则。游戏目录作为设置保存，其内容在原位置读取。

## 项目主页

- [GitHub](https://github.com/KAINEYLBS/Red-Alert-2-and-Yuri-s-Revenge-MIX-Browser) — 主站（包含发行版）
- [Gitee](https://gitee.com/KAINEYLBS/Red-Alert-2-and-Yuri-s-Revenge-MIX-Browser) — 不定期同步
- [博客园](https://www.cnblogs.com/KAINEYLB/articles/23941854/RA2AYR) — 导航页

## 功能

- 浏览文件夹、MIX 归档（包括 `.mix`、`.mmx` 和 `.yro` 容器）及嵌套 MIX 归档。
- 创建和保存 MIX 归档；添加、提取、替换、复制、重命名和删除条目。
- 从文件夹或归档根目录递归搜索，支持正则表达式匹配并显示相对路径结果。
- 预览受支持的文本、图像、SHP 动画、VXL/HVA 模型、色盘、XCC 名称数据库、WAV 音频和 Bink 视频内容。受支持的图像按内容检测，因此即使扩展名不准确也可预览。
- 按 Art 或 Rules 分段浏览 SHP 动画，支持帧范围、朝向预设、关联的动画计时详情和排除无图像数据帧；播放时会遵循所选分段对应的游戏计时和循环规则。
- 将选定的 SHP 帧导出为 PNG、BMP、JPEG、动画 WebP/GIF 或多页 TIFF，支持帧选择、成对阴影合并、阴影着色、输出扩展名选择和格式设置。
- 使用内置 XCC 名称表，也可按需下载 CnCNet 社区 MIX 名称数据库。
- 根据归档内容、INI 规则、用户自定义规则和可选的 RA2/YR 游戏目录自动选择色盘，支持剧院变体和 Art→Art 引用。
- 使用桌面界面、输出 JSON 的 CLI 或本地 stdio MCP 服务器。
- 在首选项中按类别配置应用日志，并可直接打开日志文件夹。
- 可选为当前用户注册 `.mix`、`.mmx` 和 `.yro` 容器的 Windows 资源管理器上下文菜单及文件处理程序。

## 预览支持

桌面程序的 **帮助 > 预览支持...** 会列出以下格式及限制：

| 类别 | 格式 |
| --- | --- |
| 文本文档 | `.bat`、`.cfg`、`.csv`、`.glsl`、`.htm`、`.html`、`.ini`、`.json`、`.lcf`、`.log`、`.map`、`.md`、`.mpr`、`.txt`、`.xml`、`.yrm` |
| SHP 动画 | `.shp`、`.shp-ts` |
| PCX 图像 | `.pcx`、`.mmp`* |
| 常见图像 | `.bmp`、`.gif`、`.jfif`、`.jpeg`、`.jpg`、`.png`、`.tif`、`.tiff`、`.webp` |
| 色盘 | `.pal` |
| 体素模型 | `.vxl`、`.hva` |
| XCC 名称数据 | `.dat` |
| 音频 | `.wav` |
| 视频 | `.bik`、`.bk2`、`.bink` |
| 可浏览的 MIX 容器 | `.mix`、`.mmx`、`.yro` |

`*` 只有当 `.mmp` 文件内容具有有效的 PCX 签名时，程序才会将其作为 PCX 预览。`.dat` 仅支持可识别的 XCC MIX 名称数据库。PAL 预览支持 Westwood 原始色盘、JASC 和 RIFF 格式。选择 VXL 可预览静态几何；选择 HVA 时，程序会查找同一 MIX 或文件夹中的同名 VXL，并应用 HVA 姿态，也可手动选择 HVA 帧。没有有效配对文件的 HVA 无法预览。目录和 MIX 容器用于浏览，不作为文档预览。受支持的常见图像按内容识别，因此即使扩展名不准确也可预览。

预览限制：文本条目最多显示 2 MiB，超出部分会截断；大于 64 MiB 的 DAT 条目不预览；SHP、PCX 和常见图像预览最多解码 33,554,432 个像素；大于 64 MiB 的 SHP、PCX、常见图像和 VXL 条目不预览；大于 16 MiB 或超过 1,024 帧的 HVA 不会应用；大于 128 MiB 的 WAV 和 Bink 条目不预览。

内置预览不支持的文件和归档条目，仍可直接用系统默认程序打开。

### Windows 下的 VLC 播放启动延迟

音视频预览使用 VLC。首次播放时，VLC 初始化媒体播放流程可能需要一些时间。Windows Defender 实时保护可能在首次访问 VLC 运行文件时扫描它们；扫描期间，程序界面可能短暂看起来像无响应。NVIDIA Instant Replay 也可能监测 VLC 播放并造成类似延迟，通常影响较轻。不同系统的情况会有差异；这些是可能的系统侧因素，并非每次延迟都能确定由它们造成，通常首次使用时最明显。

## 用户资料

可执行文件旁的便携式 `user-data` 文件夹用于存放用户专属数据：

- `RA2AYRMB.ini`：首选项和启动选项。
- `user-palettes/`：导入的 PAL 文件和自定义色盘规则。
- `name-sources/community/`：按需下载的社区数据库。
- `system-integration/default-app-samples/`：Windows 默认应用选择流程使用的常驻样例。
- `cache/palette-catalog/`：为已配置的游戏目录生成的色盘和 Art 规则缓存，可删除并重新生成。

以后更新时，把整个 `user-data/` 文件夹复制到新可执行文件旁即可。Windows 资源管理器注册信息单独保存在当前用户的注册表中；如果可执行文件位置改变，请到 **首选项 > 系统集成** 重新注册。

如果程序内下载社区数据库失败，点击下载按钮旁的超链接获取 `global_mix_database.dat.zip`。将文件复制到可执行文件旁的 `user-data/name-sources/community/global_mix_database.dat.zip`；如有需要请创建目录，然后重启 RA2AYRMB。

## 从源码运行

要求：Python 3.10 或更高版本。在 Windows 上创建项目环境并安装应用程序：

```powershell
py -3.10 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -e .
```

使用以下命令启动桌面程序：

```powershell
run.bat
```

## Windows 打包

如果 `temp\runtime\vlc` 中仍没有 VLC runtime，请先准备一次：

```powershell
tools\prepare_vlc_runtime.bat
```

已有运行时可跳过此步。然后在项目虚拟环境中安装 PyInstaller，再运行打包脚本：

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller
package.bat
```

打包结果位于 `temp/build/dist/RA2AYRMB/RA2AYRMB.exe`。设置、导入的色盘，以及用户选择下载的社区数据库保存在 `temp/build/dist/RA2AYRMB/user-data/` 中。

## CLI

CLI 成功时输出结构化 JSON，失败时向 stderr 输出稳定格式的错误对象。退出码 `0` 表示成功，`1` 表示操作或 I/O 失败，`2` 表示无效输入或不支持的操作。完整命令说明见 [CLI 和 MCP 文档](docs/cli_mcp.md)。

```powershell
.venv\Scripts\python.exe -m mix_browser.cli --help
.venv\Scripts\python.exe -m mix_browser.cli archive inspect "C:\Games\RA2\ra2.mix"
.venv\Scripts\python.exe -m mix_browser.cli search "C:\Games\RA2" "^unit.*\.shp$" --regex
.venv\Scripts\python.exe -m mix_browser.cli preview .\asset.shp --game-directory "C:\Games\RA2" --output .\asset.png
.venv\Scripts\python.exe -m mix_browser.cli export-shp-frames .\asset.shp .\exports --game-directory "C:\Games\RA2" --exclude-frames 3,7-9 --format png
.venv\Scripts\python.exe -m mix_browser.cli name-source download-community
```

## 开发者模式

要在 Windows 可执行版中显示开发者工具，请在命令提示符或 PowerShell 中运行 `RA2AYRMB.exe --developer-mode`。从源码目录运行时，请使用 `run-developer.bat`。开发者模式包含 Art→Art 引用检查器。

## MCP

RA2AYRMB 提供基于本地 stdio 的 MCP（Model Context Protocol）服务器，不会开启网络监听。该服务器提供归档与目录操作、搜索、预览、SHP 帧导出及 Windows 系统集成工具。将 MCP 客户端配置为启动以下命令：

```text
命令：C:\path\to\RA2AYRMB\.venv\Scripts\python.exe
参数：-m mix_browser.mcp_server
工作目录：C:\path\to\RA2AYRMB
```

可用工具和客户端配置详情见 [CLI 和 MCP 文档](docs/cli_mcp.md)。

## 文档

- [预览与色盘参考](docs/mix_browser_previews.md)
- [CLI 和 MCP 参考](docs/cli_mcp.md)
- [MIX 名称数据来源](docs/mix_name_data_sources.md)
- [许可说明](docs/licensing.md)
- [第三方声明](THIRD_PARTY_NOTICES.md)

## 许可

项目原创源代码、文档和素材采用 [GPL-3.0-or-later](LICENSE)。Windows 可执行包按 GPL-3.0 发布，并包含遵循各自许可的第三方组件。

此前发布的版本继续遵循其发布时附带的许可，已授予的权利不会被撤销。各组件的许可范围、许可文本和源码要约见[许可说明](docs/licensing.md)和[第三方声明](THIRD_PARTY_NOTICES.md)。
