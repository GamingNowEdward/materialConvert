# 安装、升级与手动卸载

[English guide](INSTALL.md) · [主说明](README_zh.md) · [更新日志](CHANGELOG_zh.md)

materialConvert v1.0.0 是独立的 Maya 2024+ 工具包（Windows 上使用 Maya 自带的 PySide）。发行压缩包名为 `materialConvert_v1.0.0.zip`，解压后只有一个顶层 `materialConvert/` 文件夹，并附带同名 `.sha256` 校验文件。

## 环境要求与限制

- **支持 Windows 上的 Maya 2024 及更高版本（Maya 2024+）**，使用 Maya 自带的 PySide。离线测试套件在 Python 3.11+ 与 PySide6 上运行，Maya 2024 集成测试使用 `mayapy`。安装器需要在带 Shelf 栏的 Maya 图形界面中运行。
- 工具本身没有外部运行时依赖，只使用 `maya.cmds` API。
- 转换或构建材质时需要相应渲染器的插件（Arnold / Redshift / V-Ray）；支持的材质类型和转换限制见[主说明](README_zh.md)。
- 本项目没有独立卸载器，请按下方手动步骤卸载。

## 发行包内容

发行包包含：

- `install.py`：独立安装入口。
- `main.py` 与 `material_convert/`：材质转换、构建和场景管理程序。
- `config/`：渲染器、材质、颜色校正、色彩空间、凹凸/法线与贴图通道 JSON 配置。
- `icons/`：Shelf 图标（`materialConvert.svg`、`materialConvert-32.png`、`materialConvert-48.png`）。
- `VERSION`、`README.md`、`LICENSE` 与 `docs/`：版本、中英文文档、许可证和更新日志。

开发文件（`tests/`、`scripts/`、`AGENTS.md`、仓库工作流、截图源文件及本地工具）不包含在发行包中。

## 从发行包安装

1. 下载 `materialConvert_v1.0.0.zip` 及同名 `.sha256` 文件。可按下例在 PowerShell 中校验压缩包哈希：

   ```powershell
   Get-FileHash .\materialConvert_v1.0.0.zip -Algorithm SHA256
   ```

   将输出与 `materialConvert_v1.0.0.zip.sha256` 中的哈希比对（校验文件内容为 `<哈希>  <文件名>`）。哈希不一致说明下载损坏或被改动，请重新获取。

2. 解压压缩包，并保留完整的顶层 `materialConvert/` 文件夹，不要删除其中的文件。

3. 在 Maya 中，把 `materialConvert/install.py` 拖入视口；必要时也可在 Maya 的 Python 环境中执行该文件。

4. 查看英文暗色安装窗口。窗口会显示发行包版本和两种安装方式的实际路径。每次打开都不预选任何方式，选择前 **Install** 按钮保持禁用。确认前不会写入发行包目录、Maya 用户脚本目录或 Shelf；取消或关闭窗口不会产生任何改动。

5. 选择一种方式并点击 **Install**：
   - **原地引用（不复制文件，In-place reference）：** Shelf 按钮直接启动解压目录中的 `main.py`。请保留该目录；如果移动或重命名目录，请从新位置再次把 `install.py` 拖入 Maya 以修复 Shelf 按钮。
   - **复制安装（Copy installation）：** 把发行文件复制到 Maya 用户脚本目录（`cmds.internalVar(userScriptDir=True)`）下的 `materialConvert/`。Shelf 按钮启动该副本，因此复制安装成功后可以删除解压源目录，工具仍能运行。

6. 安装成功后会自动打开 Material Builder & Converter 主窗口，窗口标题显示版本（`Material Builder & Converter v1.0.0`）。首次安装会在当前 Shelf 使用材质球图标创建一个 materialConvert 按钮。

### 不用 Shelf 按钮的手动启动

也可以在 Maya 的脚本编辑器（Python）中启动发行包。把 `<install-folder>` 替换为包含 `materialConvert` 的绝对目录：

```python
import runpy
runpy.run_path(r"<install-folder>/materialConvert/main.py", run_name="__main__")
```

必须使用 `run_name="__main__"` 才会打开窗口。`main.py` 会从自身路径定位项目根目录，按绝对路径加载 `material_convert`，不修改 `sys.path`。旧版先将项目根目录插入 `sys.path` 再执行 `main.py` 的 Shelf 按钮仍受支持。请使用安装器、上述命令或已有的 Shelf 按钮。

### Shelf 按钮管理

安装器通过按钮命令中的稳定标记识别自己的按钮，并跨所有 Shelf 查找。重复安装或在原地引用与复制安装之间切换时，会原位更新已有按钮而不是重复创建；无关的 Shelf 按钮不会被修改。安装器会保存 Shelf 布局，重启 Maya 后按钮仍然存在。

切换方式时会保留之前目录：原地引用不会删除 Maya 用户脚本目录中已有的副本，复制安装也不会删除解压源目录。

### 已有复制安装、备份与失败恢复

复制目标位置已有受管理的 materialConvert 安装时，安装窗口会显示检测到的版本和位置。点击 **Install** 后、写入任何内容前，会先弹出覆盖确认。确认后，完整旧目标目录（包括用户在 `config/` 下添加的自定义 JSON 配置）会被移动到已安装 `materialConvert/` 同级 `materialConvert_backups/` 文件夹下的唯一目录，成功提示会给出实际备份路径；随后在目标位置启用新发行包的配置。

安装器拒绝覆盖未知目录、符号链接、junction 或 reparse point，也拒绝与安装包目录相同或互相嵌套的复制目标；这些位置会保持不变，复制选项显示为不可用。若复制文件、保存 Shelf 布局或更新 Shelf 按钮失败，安装器会恢复目标目录和 Shelf 按钮；若更新已有按钮时只改了一部分就报错，会恢复此前的命令、图标和命令类型；若回滚本身也失败，提示会报告保留的备份路径或 Shelf 问题，不会静默吞掉。

## 升级

1. 把新发行包解压到新的目录，并在 Maya 中拖入新的 `install.py`。
2. 复制安装时，窗口显示已安装副本的版本和位置。确认覆盖提示后，完整旧目录移动到 `materialConvert_backups/`，并启用新发行包配置。成功提示显示备份位置；如仍需要旧的自定义 JSON 配置，可从该备份复制。
3. 原地引用时，用新解压目录替换旧包目录（或解压到新目录），再拖入新的 `install.py`。已有受管理 Shelf 按钮会更新到新路径和版本。原地引用模式不会删除旧副本；不再需要时请手动删除。
4. 成功后安装器会自动打开更新后的主窗口。可在安装窗口和主窗口标题中核对 v1.0.0 版本。

## 手动卸载

本项目没有独立卸载器。手动移除 materialConvert 的步骤如下：

1. 在 Maya 中关闭 Material Builder & Converter 窗口。
2. 移除 materialConvert Shelf 按钮：打开 Maya 的 **Shelf Editor**，选中包含该按钮的 Shelf 和 materialConvert 按钮，删除后保存 Shelf。删除按钮不会删除任何文件。
3. 复制安装时，在 Maya 脚本编辑器运行 `cmds.internalVar(userScriptDir=True)` 找到用户脚本目录，只删除其中的 `materialConvert` 文件夹。如果不再需要旧配置备份，可一并删除同级 `materialConvert_backups` 文件夹；需要保留备份时请保留。
4. 原地引用时，删除 Shelf 按钮后删除解压包目录即可（也可以保留目录）。若源目录已被删除，按钮会失效，但删除 Shelf 按钮仍然足够。
5. 如需确认 Shelf 按钮已消失，可重启 Maya；安装器保存的 Shelf 布局修改会在重启后生效。

不要删除 Maya 用户脚本目录中的其他文件夹；安装器只管理 `materialConvert/`，并在覆盖复制安装时创建同级 `materialConvert_backups/`。

## 故障排查

- **没有出现安装窗口：** 请确认在带 Shelf 栏的 Maya 中运行，并把解压后的 `materialConvert` 文件夹中的 `install.py` 拖入视口。该操作在 Maya 的 Python 环境中执行；在 Maya 外运行无法安装 Shelf 按钮。
- **复制安装显示不可用：** 目标位置是未知目录、链接，或与安装包目录重叠。请先检查并手动移走目标目录，或改用原地引用。
- **移动包目录后 Shelf 按钮无法启动：** 原地引用指向旧绝对路径。请从新位置再次把 `install.py` 拖入 Maya 以更新按钮。
- **Maya 提示无法保存 Shelf：** 请检查 Maya 用户配置目录和 Shelf 是否可写。失败时安装器会恢复文件与按钮并报告原因；修复权限后重试。
- **转换器无法使用某个渲染器：** 渲染器插件由 Maya 加载；请安装并启用对应插件，然后在 **Log → Config Validation** 中校验配置。

转换器用法、渲染器限制和源码仓库验证命令见[主说明](README_zh.md)。
