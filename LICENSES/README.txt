EasyPixelTool Windows x64 第三方许可和对应源码

EasyPixelTool 的原创代码和资源采用 0BSD。便携包内的第三方组件按以下各自的许可分发。
具体构建版本见本目录的 Build-versions.txt。

Qt 6.11.1 和 Qt for Python 6.11.1
---------------------------------
程序使用 Qt Base、PySide6 和 Shiboken 6 的独立动态库及 Python 扩展，
按 GNU LGPL v3 分发这些库。LGPL-3.0-only.txt 和 GPL-3.0-only.txt
为上游许可原文。Qt-and-Shiboken-attributions.txt 汇集上游 Qt Base
和 Shiboken 的许可与版权声明。Qt 的中文翻译文件来自 Qt Translations，
随包提供 GPL v3、Qt GPL 例外及该源码归档附带的 BSD 文本。

本发行版使用官方提供的库，库二进制未作修改。可从同一 GitHub Release
免费下载下列对应源码归档，也可从 Qt 官方站点下载原始文件。

GitHub Release
https://github.com/FJB-png/EasyPixelTool/releases/tag/2026.12.07

qtbase-everywhere-src-6.11.1.tar.xz
https://download.qt.io/official_releases/qt/6.11/6.11.1/submodules/qtbase-everywhere-src-6.11.1.tar.xz
SHA-256 d9594a31228aa23ad6b531719a29b45f0f3989fe6c136d45767ea179f233c1ac

pyside-setup-everywhere-src-6.11.1.tar.xz（包括 PySide6 和 Shiboken）
https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.1-src/pyside-setup-everywhere-src-6.11.1.tar.xz
SHA-256 6ffd9835bb0dd2c56f061d62f1616bb1707cfc0202b80e3165d6be087f3965e2

qttranslations-everywhere-src-6.11.1.tar.xz
https://download.qt.io/official_releases/qt/6.11/6.11.1/submodules/qttranslations-everywhere-src-6.11.1.tar.xz
SHA-256 37c02c81206594c7bb4edca85ac93e8e55a9836b70c960fde6cb0f8623ec5677

使用兼容的修改版库
------------------
关闭编辑器和导出程序后，可在解压目录中替换 _internal/PySide6 下的
Qt6*.dll、对应 Qt 插件和 Python 扩展，以及 _internal/shiboken6 下的
Shiboken 库。在 Windows x64 上使用与现有 PySide6、Qt 和 Python ABI
兼容、文件名相同的构建，或一起替换相互依赖的 Qt、PySide6 和 Shiboken
组件，再运行 EasyPixelTool.exe 或 EasyPixelExport.exe。也可以从
仓库运行应用源码以使用自行构建的 Python 包。应用允许为调试对此类库
的修改而进行逆向工程，并允许按各库许可修改和更换它们。

Python、Pillow、OpenSSL 和 PyInstaller
-------------------------------------
Python-3.14.0b1.txt 来自官方 Windows CPython 安装。本目录另外保留
CPython 原生依赖 bzip2、Expat、libffi、mpdecimal、XZ、zlib-ng、
Zstandard 和 OpenSSL 的上游许可和版权声明。
CPython 源码：https://github.com/python/cpython/tree/v3.14.0b1
Windows 构建依赖：https://github.com/python/cpython-source-deps
OpenSSL 源码：https://github.com/openssl/openssl/tree/openssl-3.0.16

Pillow-12.1.0-and-dependencies.txt 来自官方 Windows wheel，含
Pillow 和其构建所包含第三方库的许可。Pillow 的部分功能使用 FreeType。
Pillow 源码：https://github.com/python-pillow/Pillow/tree/12.1.0
FreeType 项目：https://freetype.org/

PyInstaller-6.16.0.txt 来自 PyInstaller 原始安装包，含启动器打包例外。
PyInstaller 源码：https://github.com/pyinstaller/pyinstaller/tree/v6.16.0

Microsoft Visual C++ Redistributable
------------------------------------
随包的 MSVC DLL 来自 Visual Studio 2022 的 Microsoft.VC143.CRT
x64 REDIST 目录，按该产品的分发条款提供。Microsoft-VC-Runtime.txt
是 Microsoft 官方运行库许可的纯文本副本。
官方许可：https://visualstudio.microsoft.com/license-terms/vs2022-cruntime/
可分发文件清单：https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution
