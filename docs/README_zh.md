# PBR Material Converter

[English](../README.md) | **简体中文**

**安装指南：** [安装、升级与手动卸载](INSTALL_zh.md) | [English](INSTALL.md)

**转换规格说明：** [简体中文](CONVERSION_SPEC_zh.md) | [English](CONVERSION_SPEC.md)

**渲染器 JSON 配置指南：** [简体中文](CONFIG_GUIDE_zh.md) | [English](CONFIG_GUIDE.md)

Maya 工具包，支持 Arnold / Redshift / V-Ray 之间的 PBR 材质转换、构建和场景管理。

## 安装与启动

下载 `materialConvert_v1.0.0.zip` 及同名 `.sha256` 文件，校验压缩包哈希（例如在 PowerShell 中运行 `Get-FileHash .\materialConvert_v1.0.0.zip -Algorithm SHA256`）后解压。发行包只有一个顶层 `materialConvert/` 文件夹，包含 `install.py`、`main.py`、`material_convert/`、`config/`、`icons/`、`docs/`、`VERSION`、`README.md` 和 `LICENSE`。在 Maya 中把 `materialConvert/install.py` 拖入视口。完整步骤与故障排查见[安装、升级与手动卸载指南](INSTALL_zh.md)。

- **安装窗口：** 英文暗色窗口沿用 `material_convert/ui/styles.py`，显示发行包版本和两种安装方式的实际路径，且不预选任何模式。选择前 **Install** 按钮保持禁用；确认前不会写入文件或 Shelf，取消或关闭窗口不产生改动。
- **原地引用：** 不复制文件。Shelf 按钮直接启动解压目录中的同级 `main.py`。请保留该目录；如果移动或重命名目录，请从新位置再把 `install.py` 拖入 Maya 以修复按钮。
- **复制安装：** 把发行文件复制到 Maya 用户脚本目录（`cmds.internalVar(userScriptDir=True)`）下的 `materialConvert/`。Shelf 按钮启动该副本，因此复制安装成功后可以删除解压源目录，工具仍能运行。
- **Shelf 按钮与图标：** 首次安装会在当前 Shelf 使用随包材质球图标（`icons/materialConvert.svg` 及 32/48 PNG 资源）创建一个按钮。重复安装或在模式间切换会通过稳定命令标记跨所有 Shelf 找到按钮并原位更新，不会创建重复的受管理按钮，也不会改动无关按钮。安装器会保存 Shelf 布局，重启 Maya 后仍然有效。
- **已有安装、备份与回滚：** 窗口显示检测到的已安装版本和位置。覆盖已有复制安装前会要求确认，确认后把完整旧目录（包括自定义 JSON 配置）移动到同级 `materialConvert_backups/` 下的唯一目录，提示备份路径并启用新发行包配置。切换模式时会保留之前目录（源目录或副本）。未知目录、符号链接、junction、reparse point 以及相同或嵌套路径都会被拒绝且保持原样。安装失败时恢复文件与 Shelf 按钮，并报告回滚失败。
- **版本与卸载：** 成功后安装器会自动打开 Material Builder & Converter 主窗口，窗口标题包含 `Material Builder & Converter v1.0.0`。本项目没有独立卸载器，请见[手动卸载步骤](INSTALL_zh.md#手动卸载)。
- **支持版本：** Windows 上的 Maya 2024 及更高版本（Maya 2024+），使用 Maya 自带的 PySide。工具运行时零外部依赖，只使用 `maya.cmds` API；转换或构建材质时需要对应渲染器插件。

不用 Shelf 按钮时的手动启动方式：在 Maya 的脚本编辑器（Python）中粘贴以下命令，并把 `<install-folder>` 替换为包含 `materialConvert` 的绝对目录：

```python
import runpy
runpy.run_path(r"<install-folder>/materialConvert/main.py", run_name="__main__")
```

- 必须使用 `run_name="__main__"` 才会打开窗口。把 `<install-folder>` 替换为包含 `materialConvert` 的目录（使用绝对路径；占位符本身不是有效目录名）。
- `main.py` 会从自身路径定位项目根目录，按绝对路径加载 `material_convert` 包，不修改也不重排 `sys.path`，不会改动其他工具的模块。
- 再次运行该命令会关闭旧窗口并重载包；如果当前正在转换、构建或校验，则拒绝重载。只刷新本项目的 `material_convert` 模块。
- 旧版先将项目根目录插入 `sys.path` 再执行 `main.py` 的 Shelf 按钮仍可用。请使用安装器、上述命令或已有的 Shelf 按钮。
- **发行包与源码仓库的区别：** 用户发行包包含 `install.py`、`main.py`、`material_convert/`、`config/`、`icons/`、`docs/`、`VERSION`、`README.md` 和 `LICENSE`。`scripts/`、`tests/`、仓库工作流与本地工具等开发验证资产只存在于源码仓库，不包含在用户发行包中；下方验证命令适用于源码检出，而非已安装的发行包。

## 功能

### Material Converter

![材质转换页](images/convert_tab.webp)

- 在 Arnold / Redshift / V-Ray 间批量转换 PBR 材质
- 自动识别材质类型，一键全部转换
- 支持 bump/normal 节点、颜色校正节点、置换节点的连带转换
- 跨渲染器转换会原地替换上游 CC（含任意深度的中间链与串联 CC）：转移已连接输入或常量 RGB（回读验证），将源 CC 的全部下游信号插槽重定向到目标 CC（源材质、未选中的共享材质、中间节点及 `outAlpha`/分量等精确输出），断开被替换的旧连接并保留旧节点。中间节点留在原位；不复制节点，也不插入 CC 补偿/辅助节点。同渲染器转换直接复用既有 CC 链。见[颜色校正转换](CONVERSION_SPEC_zh.md#cc)。
- **转换前请先保存场景**：原地 CC 替换会改写原网络，并可能影响共享该 CC 的未选中材质。CC 参数保留现有模式/编码限制、回读检查与 WARN issues。同一批次内共享源 CC 只转换一次并复用；整批转换是一个 Undo 步骤，失败材质会回滚其 CC 接线并上报回滚失败，之前成功的材质保持不变。
- 保留粗糙度语义：源材质以 glossiness 存储的通道（如 V-Ray `reflectionGlossiness`）自动反转
- 保留法线空间语义：object-space 法线在带空间开关的目标上保持 object，目标不支持时显式上报而不静默降级
- SG 接线事务化：任一 SG 接线失败会回滚已改写的 SG 并在结果中记录恢复情况
- 批量转换带进度条，支持单步撤销（Ctrl+Z）
- 支持 6 种材质类型：`aiStandardSurface` / `aiOpenPBRSurface` / `RedshiftMaterial` / `RedshiftOpenPBRMaterial` / `RedshiftStandardMaterial` / `VRayMtl`

### Material Builder

![Material Builder 页](images/materialBuilder_tab.webp)

- 从纹理路径一键构建完整 PBR 材质
- 支持 Color / Roughness / Glossiness（自动反相）/ Metallic / Normal / Bump / Displacement / Opacity / Transmission / Reflection / Sheen / SSS / Emission 通道
- SSS 通道支持（colorCorrect + layeredTexture）
- 置换节点链支持
- 材质类型下拉框由 `config/material/*.json` 驱动——新增材质自动出现
- 可选"加入快速选择集"开关
- 可选"Use Full Builder Pipeline"开关（默认开启）：**仅 Roughness 通道**走完整链（colorCorrect + layeredTexture + ramp）；Metallic / Opacity 恒为直连

### Batch Builder

![Batch Builder 页](images/batchBuilder_tab.webp)

- 勾选 **Include Subfolders** 可递归扫描目录，按 `config/texture_channels.json` 解析文件名并跳过含忽略词的预览图。默认跨目录合并同名材质。开启 **Separate by Directory** 后按目录分组，同名材质会加上可区分的目录前缀，构建名可编辑。
- 默认将 `rock_BaseColor_2K` 和 `rock_BaseColor_4K` 分开。启用 **Group Resolution Variants** 可将两者归入同一通道。推荐依次比较文件名标注的位深、分辨率、通道优先级和稳定的文件顺序，不读取图片元数据。`nrm16` 和 `16bit` 会识别为位深，孤立的 `_16` 默认保留为资产编号，可在 **Standalone bit-depth tokens** 里显式指定。
- 可搜索或筛选 **Unresolved**、**Unparsed** 和 **Edited**。用 **Use This Texture** 确认推荐项或改选其他文件。选 Glossiness 会启用反相，切回 Roughness 会取消反相。用 **Assign Channel** 指派通道，可选已有组或新建组，遇到重复通道需重新确认。
- **Ignore**、**Restore**、**Reset Channel**、**Rename Material** 和 **Undo Edit** 只影响本次扫描。修改目录、规则或分组后需重新扫描，可在放弃编辑前取消。
- **Build Selected** 和 **Build All** 共用 **Materials to Build** 中的决定。默认使用未解决通道的推荐项，勾选 **Skip Materials With Conflicts** 后会跳过仍有冲突的组。选定的文件丢失时仅跳过受影响的组。构建后可用 Maya 撤销整个批次。
- 可切换完整 Builder 流程（colorCorrect + layeredTexture + ramp，**仅 Roughness 通道**）或简单直连
- 支持 BaseColor / Roughness / Glossiness（自动反相）/ Metallic / Normal / Bump / Displacement / Opacity / Transmission / Reflection / Sheen / SSS（Translucency + Scattering）/ Emission

#### Custom Channel Names（自定义通道名）

`Build Options` 下方有一个**默认折叠**的面板，用来临时（**不写盘**）给通道追加/覆盖文件名匹配词，并声明要忽略的 token。展开后是**首行 `Ignore` + 三列并排**（按通道类型分组）：

```
Color      BaseColor  =
           Transmission =
           …
Scalar     Roughness  =
           Glossiness =
           …
Geometry   Normal     =
           Bump       =
           Displacement =
Ignore     =
```

**语法**

| 写法 | 含义 |
|---|---|
| `BaseColor = d, skin` | 该通道**只用**这两个词匹配（替换 `texture_channels.json` 里的别名表） |
| `BaseColor =`（留空） | 该通道沿用 `texture_channels.json` 的别名 |
| `Ignore = g, metalness` | 这些 token **永不当作通道标记**，并从材质名中剔除 |
| `# ...` | 注释（整行或行尾） |

- 通道名**大小写不敏感**（`basecolor` 等同 `BaseColor`）；单词用 `,` 分隔，逗号前后空格随意，多余/尾随逗号自动忽略。
- 点 **Scan Directory** 时生效并重建扫描器；**Colorspace** 标签页共用同一份设置（同一 `ConfigLoader`），两个页面的判定始终一致。

**匹配规则**（与 `texture_channels.json` 里的别名完全一致）

1. **token 相等**：`_d` 命中 `d`。
2. **词 + 粘连数字**：`d100`→`d`、`s050`→`s`、`b005`→`b`、`nrm16`→`nrm`、`rough4k`→`rough`。
3. **长词（≥4 字符）跨下划线**：`met_allic`→`metallic`。
4. 短词（≤3 字符）**只按完整 token** 匹配，所以 `school` 不会命中 `col`。

**关键规则：每个"字母+数字" token 都要有归宿**

文件名里每个像 `d100` / `s050` / `g025` / `b005` / `r100` / `p050` 的 token，要么落在某个通道行里，要么落在 `Ignore` 行里；**漏掉的那个会留在材质名里**，把同一套贴图拆成独立材质。

举例说明（`-` 会被当作分隔符，所以 `s050-g025` 是**两个** token）：

```
concrete-45_d100.jpg        -> BaseColor
concrete-45_b010.jpg        -> Bump
concrete-45_s050-g025.jpg   -> 需要同时处理 s050 和 g025
```

| 面板写法 | `concrete-45_s050-g025.jpg` 的材质名 |
|---|---|
| `Glossiness = s` | `concrete_45_g025` ❌ 残留 |
| `Glossiness = g` | `concrete_45_s050` ❌ 残留 |
| `Glossiness = s, g` | `concrete_45` ✅ |
| `Glossiness = s` + `Ignore = g` | `concrete_45` ✅ |

**为什么单字母要自己写**

单字母（`d`/`b`/`s`/`g`…）没有内置表，因为它们的语义**跨库不同**（`_r` 在一个库是 reflection、在另一个库是 roughness），而且不同库用不同的后缀形态（`_top` / `_front` / `(g000)`）。写进面板后它们是**普通别名**：

- ✅ **任意位置**都能匹配，所以 `concrete-52_b005_top.jpg`、`concrete-05_s100-(g000).jpg` 也能识别；
- ⚠️ 但**没有内置防误报**：`g1.png`、hash 文件名里的孤立 `_g` 会被误判成通道，需要写进 `Ignore` 排除。

**与自动规则的关系**：面板之外，扫描器还会自动把"整套文件共有"的别名 token（出现在 ≥60% 且 ≥3 个文件里，如 `_METALNESS`）当作后缀忽略 —— `Ignore` 是它的手动兜底。

### Colorspace

![Colorspace 页](images/colorSpace_tab.webp)

- 独立 **Colorspace** 标签页——file 节点色彩空间操作的**唯一 UI 入口**（Node Tools 不再提供任何 colorspace UI）
- **File Node List**：扫描场景全部 `file` 节点为可排序表格（File Node / File Path / Colorspace / Prematch Colorspace / Diagnostic）；Diagnostic 列承载匹配状态（如 `CONFLICT: ...`）并按问题严重度排序而非字母序
- **Refresh**：对每个 file 节点评估自动匹配，**不修改 scene**
- **自动匹配** 由两个 driver 驱动：**Name Driver**（通道别名来自 `config/texture_channels.json`，外加 Batch Builder 的 *Custom Channel Names* 面板设置的会话覆盖；命中通道按 `type` 决定 srgb / raw）与 **Channel Driver**（BFS 追踪全部下游连接，匹配 `commonAttributeRoles` + `config/material/*.json` 扩展的属性关键词）；最终状态 `MATCHED` / `CONFLICT` / `AMBIGUOUS` / `UNMATCHED` / `INVALID`。同一目录下被多数文件共有的别名（如整套都以 `_METALNESS` 结尾）视为**整套后缀**、不作为单个文件的证据，从而让 channel 证据说话。追踪因深度/节点预算截断时证据不完整，仅有 channel 证据的匹配会降级为 `AMBIGUOUS`（不自动应用）
- **Apply Selected** / **Apply All Matched**：仅将 `MATCHED` 结果应用到 `file.colorSpace`（单步 undo chunk），应用前逐项重新匹配，已过期的建议计入 `stale` 不写入；`CONFLICT` / `AMBIGUOUS` / `UNMATCHED` / `INVALID` 一律不自动应用
- **Manual Colorspace Assignment**：从 Maya 实际可用的 input spaces 中选择并只应用到选中行——不修改匹配规则或配置
- 选中行会同步 Maya 选择到对应 file 节点；工具按钮可对所有 file 节点设置 `ignoreColorSpaceFileRules`

### Node Tools

![Node Tools 页](images/nodeTools_tab.webp)

- **Select Nodes**：按类型批量选择（材质、文件、bump、layeredTexture、CC），排除默认材质
- **Rename Shading Engine**：批量重命名 SG 以匹配材质名称
- **Create File From P2D**：从选中的 place2dTexture 创建 file 节点，复制 2D 变换属性与 UV/Filter 连接

### Log

![Log 页](images/log_tab.webp)

- 全局结构化日志查看器，支持按级别、来源和文本过滤
- 打开日志不会改变 Maya 中的选择。要定位某个问题涉及的节点，右键点击对应日志，选择 **Select Node**。
- 面板顶部提供 Config Validation，可在 Maya 中校验全部 JSON 配置的拼写（材质 / `bumpNormal.json` / `colorCorrection/`），并校验渲染器注册表 `renderers.json` 与跨配置引用
- 创建临时节点校验 `node_type` 与每个映射属性（含 prerequisites、invert 与 displacement），结束后自动清理
- 未安装插件的渲染器尽可能自动加载，加载失败则整组跳过（绝不误报为拼写错误）

## 架构

### 数据流
```
源材质 → [源 JSON 配置] → 通用格式 → [目标 JSON 配置] → 目标材质
```

### 核心设计原则
- **配置驱动**：所有渲染器映射定义在 JSON 文件中，Python 代码中零硬编码属性名
- **CC 节点类型配置驱动**：颜色校正节点识别直接读取 `config/colorCorrection/` 定义的节点类型；在现有受支持渲染器下，新增已配置的 CC 节点类型无需维护 Python 类型列表
- **配置驱动扩展**：`config/renderers.json` 是合法渲染器、节点命名缩写（`short_name`）、Alpha Is Luminance 策略（`alpha_is_luminance`）和 Maya 原生分组（`native`）的单一来源。新增材质类型 = 在 `config/material/` 添加 JSON；在现有通用转换能力内（属性、CC、bump 映射、Maya `file` + `p2d` 纹理链、已实现的 Builder 通道策略）新增渲染器 = 注册条目并添加材质及可选 bumpNormal/CC/displacement JSON，无需修改 Python 业务代码。新增 Builder 通道策略、CC 编解码/算法或渲染器自带纹理节点仍需扩展 Python 与测试。
- **模块化转换器**：4 个独立模块分别处理属性传递、凹凸/法线、颜色校正、置换
- **按域分层的 core**：`material_convert.core` 拆分为 `config`、`scene`、`texture`、`conversion`、`builder`、`colorspace` 子包；单向依赖、内部相对导入与可离线导入的纯模块由 `tests/test_core_architecture.py` 守护
- **统一导入**：PySide 版本探测集中在 `material_convert/ui/__init__.py`
- **独立启动**。按路径加载并重载 `material_convert` 包，保留其他工具的模块和 Python 搜索路径。
- **日志系统**：统一结构化 Logger（ERROR/WARN/SKIP/INFO/DEBUG/OK）+ 环形缓冲；Log 标签页仅在可见时通过单消费者 `drain()` 镜像同步缓冲区，已淘汰的行同步从表格移除。带节点的日志可右键 `Select Node(s)` 直接选择对应节点。Logger 与 UI 模型最多各保留 `DEFAULT_MAX_RECORDS`（20,000）条记录

## 项目结构

```
materialConvert/
├── .github/
│   └── workflows/                        # GitHub Actions
│       ├── test.yml                      # pytest、日志守卫与发行源码校验
│       └── release.yml                   # 手动/标签构建发行包，以及标签触发的 Draft Release
├── config/                               # JSON 配置文件
│   ├── material/                         # 渲染器材质属性映射
│   │   ├── aiOpenPBRSurface.json
│   │   ├── aiStandardSurface.json
│   │   ├── common.json                   # 通用 PBR 参数及颜色-权重关系
│   │   ├── RedshiftMaterial.json
│   │   ├── RedshiftOpenPBRMaterial.json
│   │   ├── RedshiftStandardMaterial.json
│   │   └── VRayMtl.json
│   ├── renderers.json                    # 渲染器注册表、节点命名缩写与 Alpha Is Luminance 策略
│   ├── builder_naming.json               # Material Builder 命名约定
│   ├── bumpNormal.json                   # 凹凸/法线节点映射（input/output 统一 schema）
│   ├── colorCorrection/                  # 颜色校正节点映射
│   │   ├── aiColorCorrect.json
│   │   ├── colorCorrect.json
│   │   ├── common.json
│   │   ├── RedshiftColorCorrection.json
│   │   └── VRayColorCorrection.json
│   ├── colorSpace.json                   # 色彩空间自动匹配规则
│   └── texture_channels.json             # Batch Builder 文件名→通道规则
├── docs/                                 # 文档
│   ├── images/                           # README 预览截图（每页一张）
│   ├── CC_VERIFICATION.md                # 颜色校正转换验证报告（英文）
│   ├── CC_VERIFICATION_zh.md             # 颜色校正转换验证报告（中文）
│   ├── CHANGELOG.md                      # 变更日志
│   ├── CHANGELOG_zh.md                   # 中文版更新日志
│   ├── CONFIG_GUIDE.md                   # 渲染器 JSON 配置编写指南（英文）
│   ├── CONFIG_GUIDE_zh.md                # 渲染器 JSON 配置编写指南（中文）
│   ├── CONVERSION_SPEC.md                # 转换规格说明（英文）
│   ├── CONVERSION_SPEC_zh.md             # 转换规格说明（中文）
│   ├── INSTALL.md                        # 安装、升级与手动卸载（英文）
│   ├── INSTALL_zh.md                     # 安装、升级与手动卸载（中文）
│   ├── README_zh.md                      # 本文件
│   ├── TEST_REPORT_KB3D.md               # Storefronts 材质转换测试报告（英文）
│   └── TEST_REPORT_KB3D_zh.md            # Storefronts 材质转换测试报告（中文）
├── icons/                                # 独立材质球 Shelf 图标
│   ├── materialConvert.svg
│   ├── materialConvert-32.png
│   └── materialConvert-48.png
├── material_convert/
│   ├── core/                             # 核心引擎
│   │   ├── builder/                      # Builder 域
│   │   │   ├── __init__.py
│   │   │   ├── batch_builder.py          # 批量构建编排
│   │   │   ├── context.py                # Material Builder 共享状态
│   │   │   ├── material_builder.py       # Material Builder 核心逻辑
│   │   │   └── results.py                # BuildResult 结果模型
│   │   ├── colorspace/                   # 色彩空间匹配域
│   │   │   ├── __init__.py
│   │   │   ├── channel_driver.py         # 下游通道 BFS 追踪
│   │   │   ├── matcher.py                # ColorSpaceMatcher 调度器
│   │   │   ├── models.py                 # 匹配结果模型 / 状态枚举（纯 Python）
│   │   │   ├── name_driver.py            # 文件名角色驱动（纯 Python）
│   │   │   └── resolver.py               # role → 实际 Maya colorspace 解析
│   │   ├── config/                       # 配置域
│   │   │   ├── __init__.py
│   │   │   ├── cc_encoding.py            # schema 与 loader 共用的 CC 编码类型表
│   │   │   ├── loader.py                 # JSON 配置解析
│   │   │   ├── renderer_registry.py      # 共享渲染器注册表解析与默认值（纯 Python）
│   │   │   ├── schema.py                 # 离线 JSON 结构校验（纯 Python）
│   │   │   └── validator.py              # JSON 配置校验（Log 标签页）
│   │   ├── conversion/                   # 材质转换域
│   │   │   ├── __init__.py
│   │   │   ├── attribute.py              # 属性收集与传递
│   │   │   ├── bump.py                   # 凹凸/法线转换
│   │   │   ├── bump_reader.py            # 凹凸和法线网络读取
│   │   │   ├── cc.py                     # 颜色校正转换
│   │   │   ├── cc_mapping.py             # CC 映射与目标模式选择（纯 Python）
│   │   │   ├── cc_parameters.py          # CC 通用参数契约与读取状态（纯 Python）
│   │   │   ├── converter.py              # MaterialConverter 调度器
│   │   │   ├── displacement.py           # 置换转换
│   │   │   ├── results.py                # ConversionResult / TransferOutcome 模型
│   │   │   └── rules.py                  # 转换与校验共用的权重和通道规则
│   │   ├── scene/                        # 场景工具域
│   │   │   ├── __init__.py
│   │   │   ├── node_utils.py             # Maya 节点工具函数
│   │   │   └── prerequisites.py          # 渲染器前提条件处理
│   │   ├── texture/                      # 贴图域
│   │   │   ├── __init__.py
│   │   │   ├── candidates.py             # 贴图候选项与通道选项
│   │   │   ├── filename_match.py         # 文件名→通道匹配规则（扫描器与 Colorspace 共用）
│   │   │   ├── model.py                  # 贴图数据模型
│   │   │   └── scanner.py                # 目录扫描 / 文件名→通道解析
│   │   ├── __init__.py                   # 轻量延迟加载公开 API 门面
│   │   └── logger.py                     # 统一日志模块
│   ├── ui/                               # 用户界面
│   │   ├── tabs/                         # 六个功能标签页
│   │   │   ├── __init__.py
│   │   │   ├── batch_builder_tab.py      # Batch Builder
│   │   │   ├── builder_tab.py            # Material Builder
│   │   │   ├── colorspace_tab.py         # Colorspace（file 节点色彩空间管理）
│   │   │   ├── converter_tab.py          # 材质转换
│   │   │   ├── log_tab.py                # Log（全局日志查看器 + 配置校验）
│   │   │   └── node_tools_tab.py         # Node Tools
│   │   ├── __init__.py
│   │   ├── feedback.py                   # best-effort 操作反馈装饰器
│   │   ├── log_panel.py                  # 嵌入式全局日志查看器（拉取、过滤、QTableView）
│   │   ├── main_window.py                # 主窗口 (QMainWindow + QTabWidget)
│   │   ├── operation_state.py            # UI 操作重入守卫（忙碌状态）
│   │   ├── styles.py                     # QSS 暗色主题
│   │   └── widgets.py                    # 目标材质下拉框共用填充
│   └── __init__.py
├── scripts/                              # 仓库维护与发行脚本
│   ├── build_release.py                  # 白名单发行 ZIP 与 SHA256 生成/校验
│   ├── check_no_silent_pass.py           # CI 守卫：core/ui 禁止静默 except/print
│   └── verify_release_package.py         # 隔离 mayapy profile 发行包验证
├── tests/                                # 测试
│   ├── mayapy/                           # Maya 集成测试（本地跑，不进 CI）
│   ├── conftest.py                       # 纯套件的 maya.cmds stub
│   ├── launcher_smoke.py                 # 窗口隔离与重载检查
│   ├── README.md                         # 测试说明与覆盖表
│   ├── support.py                        # mayapy 共享测试基座（standalone + 插件）
│   ├── test_installer.py                 # 拖拽安装器对话框与事务测试
│   ├── test_release_build.py             # 发行白名单、SHA256 与工作流测试
│   └── test_*.py                         # Python 和 Qt 测试
├── .gitignore                            # 忽略缓存、本地工具目录与发行产物
├── AGENTS.md                             # AI Agent 开发指南
├── LICENSE
├── VERSION                               # 发行版本（v1.0.0）
├── install.py                            # 拖拽安装器（原地引用 / 复制安装）
├── main.py                               # 入口脚本
├── pytest.ini                            # pytest 配置（忽略 tests/mayapy）
├── README.md                             # 英文版 README
└── requirements-dev.txt                  # CI/开发依赖（pytest、PySide6）
```

## 文档

- [INSTALL_zh.md](INSTALL_zh.md) — 安装、升级与手动卸载
- [INSTALL.md](INSTALL.md) — Installation, upgrade and manual uninstall（英文版）
- [CONVERSION_SPEC.md](CONVERSION_SPEC.md) — 转换规格说明（英文）
- [CONVERSION_SPEC_zh.md](CONVERSION_SPEC_zh.md) — 转换规格说明（中文）
- 颜色校正转换验证 — [简体中文](CC_VERIFICATION_zh.md) · [English](CC_VERIFICATION.md)
- [CONFIG_GUIDE.md](CONFIG_GUIDE.md) — 渲染器 JSON 配置编写指南（英文）
- [CONFIG_GUIDE_zh.md](CONFIG_GUIDE_zh.md) — 渲染器 JSON 配置编写指南（中文）
- 颜色校正转换说明 — [简体中文](CONVERSION_SPEC_zh.md#cc) · [English](CONVERSION_SPEC.md#cc)
- 更新日志 — [简体中文](CHANGELOG_zh.md) · [English](CHANGELOG.md)
- KitBash3D Storefronts 材质转换测试报告 — [简体中文](TEST_REPORT_KB3D_zh.md) · [English](TEST_REPORT_KB3D.md)

## 开发

- 纯 Python 测试（无需 Maya）：`python -m pytest tests/ -v`
- Maya 集成测试（本地，需 Maya）：`mayapy -m unittest discover -s tests/mayapy -t tests -v`（见 `tests/README.md`）
- CI（`.github/workflows/test.yml`）在 `main` 分支 push 与 Pull Request 时，于 Ubuntu + Python 3.11 + PySide6 上运行纯 pytest、`scripts/check_no_silent_pass.py` 与发行源码校验；mayapy 套件不进 CI
- 发行包校验与本地构建：`python scripts/build_release.py --validate-only`，然后 `python scripts/build_release.py --output dist`
- 在临时 Maya profile 中验证发行包：`python scripts/verify_release_package.py --archive dist/materialConvert_v1.0.0.zip`（可用 `--mayapy` 指定路径）
- `.github/workflows/release.yml` 在手动运行与 `v*` 标签下只构建一次发行包，默认权限为只读；仅 `v*` 标签的独立发布 job 拥有 `contents: write`，下载并复用已上传的压缩包、校验文件与提取的更新日志来创建草稿 GitHub Release。

## License

MIT
