# 代码结构

EasyPixelTool 简单像素工具使用 Python 和 PySide6。主画布由 `QOpenGLWidget` 承载，棋盘背景通过重复纹理绘制。界面在后台线程导出，命令行直接调用相同的导出入口。两者都使用与像素预览相同的像素边界和蒙版计算。

## 源文件

| 文件 | 职责 |
| --- | --- |
| `Scripts/main.py` | 启动应用、设置中文本地化和样式、定位便携设置 |
| `Scripts/editor.py` | 菜单、工具栏、项目标签、对象树、快捷键和编辑命令 |
| `Scripts/project.py` | 项目读写、骨骼变换、关键帧、层级操作和撤销历史 |
| `Scripts/canvas.py` | OpenGL 画布、相机、拾取、绘画草稿和拖动手柄 |
| `Scripts/scene.py` | 场景变换、折线像素化、多边形扫描线、蒙版和层级绘制 |
| `Scripts/timeline.py` | 固定表头的关键帧表格和拖动交互 |
| `Scripts/colors.py` | 联动的 RGB、HSV、不透明度面板和色块 |
| `Scripts/dialogs.py` | 项目、路径、快捷键、导出参数和可视化选区 |
| `Scripts/exporting.py` | PNG、精灵表和 GIF 编码及文件替换 |
| `Scripts/export_cli.py` | 无窗口的导出命令，解析参数并输出 JSON 结果 |
| `Scripts/settings.py` | 最近文件、项目目录和快捷键配置 |
| `Scripts/diagnostics.py` | 可选的界面卡顿诊断 |
| `Scripts/build.ps1`、`Scripts/EasyPixelTool.spec` | 将编辑器和命令行打包到同一目录并共用运行库 |

## `.easypixel` 格式

项目以 UTF-8 JSON 保存，格式版本为 `1`。帧号从 `1` 开始。项目包含 `version`、`width`、`height`、`frame_count`、`fps`、`loop`、`recent_colors`、`bones`。颜色用 `[红, 绿, 蓝, 不透明度]` 表示，每项范围为 `0–255`。项目名称取自项目文件名。

- 每根骨骼包含 `id`、`name`、`parent`、`pose_keys`、`texture_keys`。根骨骼的 `parent` 为 `null`。两条轨道是以帧号字符串为键的 JSON 对象。每个骨骼必须包含位置关键帧 `"1"`，超出总帧数的键保留到画布扩帧后使用。
- 骨骼和同一贴图内图形的列表保存各自的同级顺序。骨骼可带有 `child_order`，用子级 ID 记录对象树中骨骼与图形混排的位置。图形绘制顺序仍以层级为优先依据。
- 位置关键帧包含 `x`、`y`、`angle`、`length`。角度以度为单位，范围 `(-180, 180]`。骨骼长度必须为正。根骨骼的起点是画布坐标，子骨骼的起点和角度相对于父骨骼。子骨骼长度独立。
- 贴图关键帧是当前骨骼的完整图形列表。每项包含 `id`、`parent`、`name`、`kind`、`layer`、`color`、`vertices`。`kind` 为 `line` 或 `polygon`。直接附在骨骼上的图形将 `parent` 写成 `null`，有图形父级时写同一贴图列表中的父图形 ID。同一图形跨帧复用 ID。跨骨骼转移后，已有后续贴图中的同一 ID 可以恢复为那个时刻的归属。
- 子骨骼起点和图形顶点的局部坐标以所属父骨骼起点为原点。映射到画布时，先把局部 `x` 乘以父骨骼长度，随后整体旋转和平移，局部 `y` 的缩放恒为 1。画布编辑通过逆变换保存坐标。

编辑器把一次提交记录为一次可撤销修改。拖动期间先预览值，松开后一次提交。撤销记录复用未改动的轨道容器和关键帧内容。编辑关键帧时替换内容，避免修改其他帧或历史记录。播放用二分查找定位关键帧，按帧时间推进，预览最高约 60 次每秒。像素画布在可见区域附近生成路径，预览和每次导出分别缓存少量可重用的像素路径。GIF 逐帧编码至导出临时文件。

项目保存先写同目录临时文件，再原子替换目标。对检测到的 Windows 文件锁会短暂重试。打开文件时校验轨道、顶点和父子关系等字段。导出先完成编码再写入目标路径。单文件替换是原子的，批量导出提交失败时会尝试回滚。精灵表直接渲染到目标图像的各帧位置。

## 运行与打包

在项目根目录安装运行依赖并打开源码版：

```powershell
python -m pip install -r Scripts/requirements.txt
python Scripts/main.py
```

源码运行使用 `Release/Development/AppData/data.json`。首次保存快捷键或访问项目时创建这个文件。

正式便携包使用 Windows x64 的 Python 3.14.0b1、`Scripts/requirements-release.txt` 中的依赖版本，以及 Visual Studio 2022 x64 CRT REDIST 文件。脚本会通过 vswhere 定位运行库，也可传入 `-CrtDirectory`。

```powershell
python -m pip install -r Scripts/requirements-release.txt
powershell -ExecutionPolicy Bypass -File Scripts/build.ps1
```

成品位于 `Release/EasyPixelTool/`，包含编辑器、命令行导出工具、共用的 `_internal`、图标、`AppData`、`README.md` 和第三方许可。再次打包会保留该目录的 `AppData/data.json`。使用 `-Archive Release/EasyPixelTool-windows-x64.zip` 会从干净的打包目录生成 ZIP，内含空白设置。分发的 Qt 模块由 spec 中的列表限定，发布时同时提供对应的上游源码归档。

安装 `pytest` 后，可用 `python -m pytest -q Scripts/tests` 验证骨骼变换、关键帧、蒙版、导出和无窗口命令行。源码环境可用 `python Scripts/export_cli.py --help` 查看命令。
