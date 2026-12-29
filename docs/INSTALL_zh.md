# 安装、升级与手动卸载

[English](INSTALL.md) | **简体中文** · [首页](README_zh.md)

materialConvert v1.1.2 是独立的 Maya 工具包，支持 Windows 上的 Maya 2024 及更高版本，使用 Maya 自带的 PySide。发行压缩包为 `materialConvert_v1.1.2.zip`，解压后只有一个顶层 `materialConvert/` 文件夹，并附带 `materialConvert_v1.1.2.zip.sha256` 校验文件。本项目没有独立卸载器。

## 环境要求与限制

- **支持环境：** Windows 上的 Maya 2024 及更高版本，使用 Maya 自带的 PySide。安装器需要在带 Shelf 栏的 Maya 图形界面中运行。
- 工具没有外部运行时依赖，只使用 `maya.cmds`。
- 转换或构建材质时，需要安装并可加载对应渲染器的插件（Arnold、Redshift、RenderMan 或 V-Ray）。发行包支持的材质类型和版本限制见[兼容性](guide/COMPATIBILITY_zh.md)；`PxrSurface` 需要 Maya 2027 上的 RenderMan for Maya 28.0。
- 本项目没有独立卸载器，请按下方手动卸载步骤操作。

## 发行包内容

解压后的 `materialConvert/` 文件夹包含：

- `install.py`：独立拖拽安装器。
- `main.py` 与 `material_convert/`：Material Builder & Converter 应用程序。
- `config/`：渲染器、材质、颜色校正、色彩空间、凹凸/法线与贴图通道 JSON 配置。
- `icons/`：Shelf 图标资源（`materialConvert.svg`、`materialConvert-32.png`、`materialConvert-48.png`）。
- `docs/`：中英文指南、参考、开发与验证文档、安装指南和更新日志。
- `VERSION`、`README.md` 与 `LICENSE`。

测试、仓库脚本、工作流定义和本地工具等开发文件不包含在发行包中，只存在于源码仓库。运行期生成的 `logs/` 目录也不包含在发行包中；它位于安装根目录（`materialConvert/`）下，用于保存每次显式操作的 Markdown 报告及原始日志。

## 校验与解压

1. 下载 `materialConvert_v1.1.2.zip` 及同名 `.sha256` 文件，并校验压缩包哈希，例如在 PowerShell 中运行：

   ```powershell
   Get-FileHash .\materialConvert_v1.1.2.zip -Algorithm SHA256
   ```

   将输出与 `materialConvert_v1.1.2.zip.sha256` 中的哈希比对；校验文件内容为 `<哈希>  <文件名>`。哈希不一致说明下载损坏或被改动，请重新获取。

2. 解压压缩包并保留完整的顶层 `materialConvert/` 文件夹，不要删除其中的文件。

## 从发行包安装

1. 在 Maya 中把 `materialConvert/install.py` 拖入视口；必要时也可在 Maya 的 Python 环境中执行该文件。
2. 查看英文暗色安装窗口（`materialConvert Installer v1.1.2`，样式来自 `material_convert/ui/styles.py`）。**Package and current installation** 区域显示发行包版本、安装包所在位置、已有复制安装状态和 Shelf 状态。窗口不预选任何安装方式，选择前 **Install** 按钮保持禁用。确认前不会向安装包目录、Maya 用户脚本目录或 Shelf 写入任何内容；点击 **Cancel** 或关闭窗口不会产生改动。
3. 选择一种方式并点击 **Install**：
   - **原地引用（不复制文件，In-place reference）：** Shelf 按钮直接启动解压目录中的 `main.py`。请保留该目录；如果移动或重命名目录，请从新位置再次把 `install.py` 拖入 Maya 以修复 Shelf 按钮。窗口会显示按钮实际使用的启动路径。
   - **复制安装（Copy installation）：** 把发行文件复制到 Maya 用户脚本目录（`cmds.internalVar(userScriptDir=True)`）下的 `materialConvert/`。Shelf 按钮启动该副本；复制安装成功后可以删除解压源目录，工具仍能运行。如果目标位置不允许安装，窗口会禁用该选项并显示原因。
4. 复制安装的目标位置已有受管理副本时，点击 **Install** 后、写入任何内容前会先弹出覆盖确认。提示会显示检测到的旧版本、位置和备份目录，默认按钮为 **No**。确认 **Yes** 后，完整旧文件夹（包括 `config/` 下用户添加的自定义 JSON 配置）会被移动到唯一的备份目录，然后在目标位置启用新发行包配置。
5. 安装成功后，如果覆盖过旧副本，信息窗口会显示准确的备份路径。随后安装器会自动打开已安装的 `main.py`，主窗口标题显示 `Material Builder & Converter v1.1.2`。首次安装会在当前 Shelf 使用随包材质球图标创建一个 `materialConvert` 按钮；重复安装会原位更新已有的受管理按钮。
6. 安装失败时，错误窗口会说明原因。安装器会尽可能恢复目标文件夹和 Shelf 按钮，并报告任何回滚失败，不会静默吞掉。若安装已成功但主窗口无法打开，窗口会说明安装已完成，并提示使用 Shelf 按钮或手动启动。

### 不用 Shelf 按钮的手动启动

也可以在 Maya 的脚本编辑器（Python）中启动已安装或解压的发行包。请把 `<install-folder>` 替换为包含 `materialConvert` 的绝对目录：

```python
import runpy
runpy.run_path(r"<install-folder>/materialConvert/main.py", run_name="__main__")
```

- 必须使用 `run_name="__main__"` 才会打开窗口。请把 `<install-folder>` 替换为包含 `materialConvert` 的目录（使用绝对路径；占位符本身不是有效目录名）。
- `main.py` 会从自身路径定位项目根目录，按绝对路径加载 `material_convert`，不修改也不重排 `sys.path`，不会改动其他工具的模块。
- 再次运行该命令会关闭旧窗口并重载包；如果当前正在转换、批量构建、色彩空间写入、执行节点工具操作或配置校验，则拒绝重载。只刷新本项目的 `material_convert` 模块。
- 旧版先将项目根目录插入 `sys.path` 再执行 `main.py` 的 Shelf 按钮仍受支持。请使用安装器、上述命令或已有的 Shelf 按钮。

### Shelf 按钮管理

安装器通过按钮命令首行的稳定标记识别自己的按钮，并搜索所有 Shelf。已有受管理按钮时，会原位更新其命令和图标；如果发现多个受管理按钮，窗口会提示只更新第一个。无关的 Shelf 按钮永远不会被修改。没有找到受管理按钮时，安装器会在当前 Shelf 使用材质球图标创建一个按钮，并保存 Shelf 布局，因此重启 Maya 后按钮仍然存在。

重复安装，或在原地引用与复制安装之间切换时，会更新同一个受管理按钮，不会创建重复按钮。切换方式时会保留之前的目录：原地引用不会删除 Maya 用户脚本目录中已有的副本，复制安装也不会删除解压源目录。

### 已有复制安装、备份与失败恢复

复制安装的目标位置是 Maya 用户脚本目录下的 `materialConvert/`。目标位置已有受管理的安装时，安装窗口会显示检测到的版本和位置。选择复制方式并点击 **Install** 后，写入任何内容前会先弹出覆盖确认。确认后，完整旧目标文件夹（包括 `config/` 下的自定义 JSON 配置）会被移动到已安装 `materialConvert/` 同级 `materialConvert_backups/` 文件夹下的唯一目录。随后在目标位置启用新发行包配置；旧自定义配置不会自动合并，如仍需要请从提示的备份路径手动复制。

安装器拒绝修改不安全或有歧义的目标，并在窗口中将复制安装显示为不可用且说明原因：

- 目标是文件、不是 materialConvert 安装的未知文件夹、符号链接、junction 或 reparse point。
- 目标与安装包目录相同或互相嵌套。
- Maya 用户脚本目录不存在。
- 备份路径是符号链接、junction、reparse point 或非文件夹条目。
- 安装包目录不完整。

如果目录完整的安装包内部包含符号链接、junction、reparse point 或不支持条目，复制过程中会拒绝并作为安装失败报告。

复制安装会先在 Maya 用户脚本目录内创建一个临时暂存文件夹存放新文件，备份已有受管理文件夹，再放置新文件夹、更新 Shelf 按钮并保存 Shelf 布局。若复制、放置文件、更新 Shelf 按钮或保存 Shelf 失败，安装器会回滚目标文件夹和 Shelf 按钮。已有按钮只更新了一部分时，会恢复其原先的命令、图标和命令类型。本次新建的空备份目录会尽可能清理。任何回滚问题（包括残留的备份路径或 Shelf 问题）都会写入失败提示，不会被隐藏。

## 升级

1. 把新发行包解压到新的文件夹，并在 Maya 中拖入新的 `install.py`。
2. 复制安装时，窗口会显示已安装副本的版本和位置。确认覆盖提示后，完整旧目录会移动到 `materialConvert_backups/`，并启用新发行包配置。如仍需要旧的自定义 JSON 配置，请从成功提示给出的备份路径复制。
   复制安装覆盖更新时，安装器会把旧安装的 `logs/` 历史目录保留并合并到新安装中（旧目录仍保留在备份里）；复制、保留或放置失败时按原有回滚流程恢复旧目录与 Shelf。
3. 原地引用时，用新解压目录替换旧包目录，或把新包解压到新目录，然后再次把新的 `install.py` 拖入 Maya。已有受管理 Shelf 按钮会更新到新路径和版本。原地引用不会删除旧的复制安装；不再需要时请手动删除。原地替换旧包目录前，如要保留其中的 `logs/` 历史，请先手动将 `logs/` 复制或移动到新包目录。
4. 成功后安装器会自动打开更新后的主窗口。可在安装窗口和主窗口标题（`Material Builder & Converter v1.1.2`）中核对版本。

## 手动卸载

本项目没有独立卸载器。手动移除 materialConvert 的步骤如下：

1. 在 Maya 中关闭 Material Builder & Converter 窗口。
2. 移除 `materialConvert` Shelf 按钮：打开 Maya 的 **Shelf Editor**，选中包含该按钮的 Shelf，删除按钮后保存 Shelf。删除按钮不会删除任何文件。
3. 复制安装时，在 Maya 脚本编辑器运行 `cmds.internalVar(userScriptDir=True)` 找到用户脚本目录，只删除其中的 `materialConvert` 文件夹。如果不再需要旧配置备份，可一并删除同级 `materialConvert_backups` 文件夹；需要保留备份时请保留。
4. 原地引用时，删除 Shelf 按钮后删除解压包目录即可（也可以保留目录）。若源目录已被删除，按钮会失效，但删除 Shelf 按钮仍然足够。
5. 如需确认 Shelf 按钮已消失，可重启 Maya。安装器保存的 Shelf 布局修改会在重启后生效。

不要删除 Maya 用户脚本目录中的其他文件夹。安装器只管理 `materialConvert/`，并在覆盖复制安装时创建同级 `materialConvert_backups/` 文件夹。

## 使用前的注意事项

**转换前请先保存场景。** 跨渲染器转换会原地替换上游颜色校正（CC）链，包括任意深度的中间节点与串联 CC，并把所有下游信号插槽重定向到替换节点，包括共享该 CC 的未选中材质。旧 CC 节点与中间节点保留在场景中，不创建克隆节点或补偿节点。同渲染器转换直接复用既有 CC 链，不改写网络。同一批次内共享源 CC 只转换一次并复用；某材质失败会回滚自身的 CC 接线并报告回滚失败，之前已成功的材质保持转换结果。整批转换是一个 Undo 步骤。六个标签页的操作与完整转换说明见[用户指南](guide/USER_GUIDE_zh.md)。

## 故障排查

- **没有出现安装窗口：** 请确认在带 Shelf 栏的 Maya 中运行，并把解压后的 `materialConvert` 文件夹中的 `install.py` 拖入视口。拖拽操作在 Maya 的 Python 环境中执行；在 Maya 外运行无法安装 Shelf 按钮。若提示找不到解压包目录，请直接从完整的 `materialConvert` 文件夹把 `install.py` 拖入 Maya。
- **复制安装显示不可用：** 目标或备份路径不安全、用户脚本目录不存在，或目标与安装包目录重叠。请检查并手动移走或删除目标，或改用原地引用。
- **移动包目录后 Shelf 按钮无法启动：** 原地引用指向旧绝对路径。请从新位置再次把 `install.py` 拖入 Maya 以更新按钮。
- **Maya 提示无法保存 Shelf：** 请检查 Maya 用户配置目录和 Shelf 是否可写。失败时安装器会恢复文件与 Shelf 按钮并报告原因；修复权限后重试。
- **Shelf 上存在多个旧 materialConvert 按钮：** 安装器只更新找到的第一个受管理按钮，并在窗口中提示。需要时请在 Shelf Editor 中手动删除多余的旧按钮。
- **转换器无法使用某个渲染器：** 渲染器插件由 Maya 加载。请安装并启用对应插件，然后在 **Log → Validate All JSON Configs** 中校验。依赖缺失或加载失败插件的材质会被跳过或在该处报告，不会被误报成拼写错误。
- **重新加载时提示忙碌：** 当前仍有转换、批量构建、色彩空间写入、节点工具操作或配置校验在运行。请等待结束后再运行启动命令。

工具用法、支持的材质限制和版本历史见[用户指南](guide/USER_GUIDE_zh.md)、[兼容性](guide/COMPATIBILITY_zh.md)与[更新日志](CHANGELOG_zh.md)。
