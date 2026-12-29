# 用户指南

[English](USER_GUIDE.md) | **简体中文** · [首页](../README_zh.md)

本指南介绍 Material Builder & Converter v1.1.2：如何启动窗口、六个界面标签页以及各自的日常操作。相关文档：[安装、升级与手动卸载](../INSTALL_zh.md) · [兼容性](COMPATIBILITY_zh.md) · [转换参考](../reference/CONVERSION_zh.md) · [颜色校正参考](../reference/COLOR_CORRECTION_zh.md) · [配置参考](../reference/CONFIGURATION_zh.md)。

可以通过 `materialConvert` Shelf 按钮打开工具，或按[安装指南](../INSTALL_zh.md)手动启动。主窗口标题为 `Material Builder & Converter v1.1.2`，使用暗色主题；标签栏从左到右为：**Converter**、**Material Builder**、**Batch Builder**、**Colorspace**、**Node Tools** 和 **Log**。

[材质转换](#converter) · [材质构建](#material-builder) · [批量构建](#batch-builder) · [色彩空间](#colorspace) · [节点工具](#node-tools) · [日志与配置校验](#log)

## 各标签页共用行为

- **同一时间只运行一个操作。** 批量转换、Material Builder 构建、Batch Builder 扫描/构建、色彩空间写入、节点工具操作或配置校验运行期间，所有标签页的操作控件都会被禁用。其他标签页的第二次提交会被拒绝，直到当前操作结束。Maya 场景命令仍在 Maya 主线程中执行；进度条大约每 5 个材质刷新一次，并在最后一个材质时必定刷新。
- **撤销。** 批量转换、单次 Material Builder 构建、Batch Builder 批次、色彩空间写入和 file 节点规则开关都包裹在 Maya Undo chunk 中。一次 Ctrl+Z 将一个完整操作作为一个步骤撤销。转换会保留旧材质、颜色校正节点和中间节点在场景中，只改动着色引擎接线以及被转换的链接。
- **反馈与日志。** 所有操作都把结构化记录写入同一个日志系统。视口结果横幅按严重级别显示：失败优先，其次是完成但存在问题，否则为成功（`failed > partial wiring > with issues > success`）；部分接线属于保留的诊断能力，通常表现为已回滚的失败。意外操作失败还会弹出错误窗口。警告和错误可携带节点引用，详见 **Log** 标签页。
- **配置驱动的列表。** 目标材质、节点命名、凹凸/法线映射、颜色校正映射、色彩空间别名和贴图通道规则都来自 `config/` 下的 JSON 文件。新增已配置的材质类型后，Material Builder 与 Batch Builder 的目标列表会自动更新。
- **自动操作报告。** 每个显式操作（Converter 转换、Material Builder 构建、Batch Builder 扫描与批量构建、Colorspace 操作、Node Tools 操作及配置校验）在提交被接受后自动保存一份 UTF-8 Markdown 报告：`logs/<场景文件名（不含扩展名）>/YYYY-MM-DD_HH-MM-SS_<操作类型>[_<渲染器>].md`。未保存场景使用 `Untitled`，同名场景共用目录，非法文件名字符会被替换；同秒或并发操作通过独占创建和追加序号避免覆盖。打开窗口、切换标签页不会生成文件。操作进行中按时间追加包含 DEBUG 在内的原始日志：非 DEBUG 记录写入后立即刷新，DEBUG 记录仅在距上次刷新至少 0.25 秒时刷新；结束时统一刷新并收尾，没有后台定时器或线程。结束后在文件开头写入结构化正文，末尾追加 `Detailed Log` 代码块。异常被正常收尾时报告仍会记录该错误；若最终整理失败或进程被强制中断，磁盘保留已经刷新的记录（尚未刷新的 DEBUG 缓冲可能丢失）。导出正文、全文及 Log 页 Copy 的文本会做尽力而为的脱敏（绝对路径脱敏为通常保留末段名称的形式，并替换当前用户名和机器名）；实时日志查看器本身不改写记录。报告写入失败只告警一次且不会中断业务，内存中的结构化正文仍可复制；全文仅在本次记录采集完整时可用，不可用时会明确提示。历史日志完全由用户自行管理，没有自动清理。

<a id="converter"></a>
## 1. Converter（材质转换）

![Converter 标签页](../images/convert_tab.webp)

**Converter** 标签页通过通用 PBR 属性映射，把场景中已有材质转换为其他材质类型。对每个材质而言，着色引擎接线要么全部提交，要么不提交；所有降级都会作为警告或 issue 上报。

### 选择来源（Selection Source）

- **Selected Objects** 是当前 Maya 选择的只读摘要：显示前 5 个节点名，数量更多时追加 `(+N more)`，未选择时显示 `(Nothing Selected)`。
- 点击 **Refresh** 查询当前 Maya 选择。直接选中的材质节点会直接采用；如果选择中没有材质，则从选中的多边形形状经其着色引擎的 `surfaceShader` 连接回溯材质。重复材质会被去除。**Found Materials** 列表显示每个源材质及其配置的显示名称，例如 `materialName (Arnold Standard Surface)`。
- 没有选择、没有找到材质或查询失败时都会写入日志，列表也反映对应结果。修改 Maya 选择后请再次点击 **Refresh**。点击 **Convert All Materials** 时会快照当前列表，因此运行期间选择变化不会改变批次内容。

### 转换设置（Conversion Settings）

- **Target Engine/Shader** 列出 `config/material/` 中配置的全部材质，按 node_type 排序。随包配置包含：

| 渲染器 | 材质 node_type | 界面显示名称 | 转换后材质后缀 |
|---|---|---|---|
| Arnold | `aiOpenPBRSurface` | Arnold OpenPBR Surface | `_aiPBR` |
| Arnold | `aiStandardSurface` | Arnold Standard Surface | `_aiStd` |
| Redshift | `RedshiftMaterial` | Redshift Material | `_rsStd` |
| Redshift | `RedshiftOpenPBRMaterial` | Redshift OpenPBR | `_rsPBR` |
| Redshift | `RedshiftStandardMaterial` | Redshift Standard Material | `_rsStdMat` |
| RenderMan | `PxrSurface` | RenderMan PxrSurface | `_pxrSurf` |
| V-Ray | `VRayMtl` | V-Ray | `_vray` |

- 转换后材质名称为 `<sourceMaterial>_<suffix>`，使用上表后缀；若名称已存在，Maya 可能自动 uniquify。目标材质创建后会接到源材质的着色引擎上。旧材质节点永不删除，只会从着色引擎断开。

### Convert All Materials

1. 先点击 **Refresh** 把源材质放入 **Found Materials**，选择目标材质类型，再点击 **Convert All Materials**。本标签页不提供预览或单独的“仅转换选中项”命令。
2. 转换队列为空时操作报错停止；未选择目标类型时也会停止。node_type 已与目标相同的材质会被跳过，并以 `SKIP` 记录（`already ...`）。
3. 对其余每个材质，转换器识别源与目标配置、创建目标材质、应用目标前置条件、传递属性，并处理凹凸/法线、颜色校正和置换，最后提交着色引擎接线。结果会汇总到日志和视口横幅。
4. 批量过程中进度条显示已完成数/总数。完成后 Maya 会选中新转换的材质，标签页也会根据当前选择刷新材质列表。

<a id="copy-report"></a>
### Copy Report（转换快捷复制）

- **Convert All Materials** 旁有一个分体下拉按钮 **Copy Report**。首次转换前和转换过程中保持禁用；一次转换结束后保存不可变报告快照，即使全部失败也可复制。切换目标、清空实时日志、切换场景或执行其他操作都不会改变最近一次转换报告；下一次转换完成后替换快照。
- 主按钮和菜单项 **Copy Report** 默认把最近一次转换的英文 Markdown 正文复制到剪贴板（不含 `Detailed Log`），与磁盘文件正文一致。成功后按钮短暂显示 `Copied!`，不弹窗；剪贴板失败时给出提示并保持可重试。菜单 **Copy Full Report** 复制包含完整原始日志（含 DEBUG）的全文；**Open Report** 用系统默认程序打开报告文件；**Open Log Folder** 打开该报告所在目录。文件写入失败、最终化失败或被删除时，仍可从内存复制正文；全文仅在记录采集完整时可用，不可用时会明确提示而不会复制截断日志；不可用的文件操作会禁用或提示。
- 转换报告正文依次包含 **Overview**、**Summary**、**Issues & Failures**、**Material Results**、**Network Changes**、**Diagnostics**，文件末尾另有 **Detailed Log**。Overview 展示结果、时间、Maya 版本、目标渲染器与材质、范围、耗时；Summary 分列正常成功与带问题成功，给出材料总数分母、百分比、成功率（空批次标为 n/a）及源材质类型分布；Issues & Failures 优先列出失败/警告的原因、插槽、参数值、场景影响、回滚状态和基于已知原因码的建议，并区分浮动材质与 SG 提交失败；Material Results 逐材质列出新旧名称、源类型、已接线/总 SG 数与状态；Network Changes 统计材质创建、SG 改接、凹凸/法线、置换、反转、颜色校正等操作，区分创建、替换、复用、提交与回滚并去重共享节点，无法完整确认影响范围时明确标注；Diagnostics 汇总重复诊断，空章节会省略。

### 转换结果

| 结果 | 含义 |
|---|---|
| **Converted（已转换）** | 目标材质已创建，传递完成，所有源着色引擎都已改接到它，且没有上报 issue。 |
| **Converted with issues（转换完成但存在问题）** | 转换完成，但记录了非关键通道、CC、凹凸/法线、置换、限制说明或 `alphaIsLuminance` 的 WARN issue。请查看日志条目并复核渲染结果。 |
| **Failed / unwired（失败 / 未接线）** | 转换或着色引擎提交失败。`unwired` 表示材质已创建但没有任何着色引擎采用它，因此场景仍渲染旧材质。若前面的着色引擎已接线而后续连接失败，所有实际改写过的 SG 插槽都会回滚，日志会报告回滚前曾接线的着色引擎数量。 |
| **Skipped（已跳过）** | 源类型无法识别，或已经等于目标类型。以 `SKIP` 记录。 |

### 转换行为与注意事项

- **属性映射。** 通用属性通过源与目标 JSON 配置映射，Python 不硬编码渲染器属性名。源材质以 glossiness 存储的通道会按源 `material.invert` 条件反转为 roughness（例如 `VRayMtl` 的 `useRoughness` 模式；属性读取失败时会记录警告并保守地假定需要反转）。没有贴图连接且为纯黑的颜色，会通过 `config/material/common.json` 的 `color_weight_pairs` 自动把对应权重归零。非有限浮点数（`NaN`/`Inf`）会被拒绝并记为 issue；颜色/标量类型不匹配会自动广播或取第一个通道；不支持的有符号各向异性方向丢失以及各材质 `limitations` 都会作为 issue 上报。
- **凹凸/法线与置换。** 凹凸和法线节点使用 `config/bumpNormal.json` 检测并转换；目标带法线空间开关时会保留法线空间语义，目标没有开关时把 object-space 法线显式上报为不支持，不会静默降级。置换按着色引擎转换；共享同一源置换的着色引擎会复用同一个目标置换节点。渲染器专用着色引擎插槽与回退到标准插槽由 `config/renderers.json` 和材质配置声明。
- **着色引擎事务化提交。** 改接前，转换器为每个源着色引擎快照表面与置换插槽。快照无法读取，或目标插槽上连着无关节点时，转换会在改动任何内容之前中止并上报 `unwired`。提交过程中任一连接失败，只恢复实际改写过的 `(着色引擎, 插槽)` 对，并把该材质上报为失败；绝不会把一半新一半旧的场景当成成功。
- **外来原生节点与无目标映射的值。** 上游节点若匹配其他渲染器的原生模式，会产生 WARN issue，提示它们在目标渲染器中可能无法求值；网络不会被改接。源侧的非中性值没有目标映射时，会产生 `no target mapping; source value omitted` issue，而不是静默丢弃。
- **颜色校正与保存警告。** 颜色校正的全部细节见[颜色校正参考](../reference/COLOR_CORRECTION_zh.md)。

> **转换前请先保存场景。** 跨渲染器转换会原地替换上游颜色校正（CC）节点，包括任意深度的中间节点与串联 CC 链。它会转移已连接输入或常量 RGB（并回读验证），把所有下游信号插槽重定向到替换节点——包括源材质、共享该 CC 的未选中材质、中间节点，以及分量或 alpha 等精确输出插槽——断开被替换的旧链接，并保留旧 CC 节点与中间节点在原位。不会创建克隆节点或 CC 补偿节点。同渲染器转换直接复用既有 CC 链，不改写网络。同一批次内共享源 CC 只转换一次并复用；每个材质有自己的 CC 边事务，某材质失败会回滚自身的 CC 接线并报告任何回滚失败，之前已成功的材质保持转换结果。CC 参数写入沿用现有模式、编码、守卫与回读规则，无法表达的值会记为 WARN issue。

- **CC 输出角色与缺少目标配置。** 目标 CC 必须提供源输出使用的输出角色。目标配置缺少所需角色时，转换以 `output_role_missing` 关键失败，回滚该材质的 CC 边改动，并且不提交新的着色引擎接线。目标渲染器完全没有 CC 配置时：带上游输入的直连 CC 以 WARN issue `target_cc_missing` 旁路处理；仅有常量输入的直连 CC 以 `bypass_input_missing` 关键失败；间接或串联 CC 链记为不支持并保持网络不动。
- **配置化金属度近似。** 材质配置可以为没有直接金属度输入的材质声明 `metallic_model`（随包配置为 `PxrSurface` 声明了它）。此时转换器会联合 `baseColor`、`baseColorWeight`，使用常量值或已验证的单通道灰度 PNG 统计量近似金属度，反向推断也使用同一模型。不会创建辅助节点、算术节点、预转换节点或金属度补偿节点，也绝不修改源 `file` 节点或共享上游属性。每次近似、损失、采用输入以及被拒绝或有歧义的反向推断都会记为 WARN issue；近似并非精确金属度，需要复核渲染结果。适用条件详见[转换参考](../reference/CONVERSION_zh.md)。
- **Alpha Is Luminance。** 转换成功（包括所有必需的着色引擎接线）后，转换器可能为通过 `outAlpha` 驱动目标的源 `file` 节点开启 `alphaIsLuminance`（`opacity` 通道豁免）。是否执行由 `config/renderers.json` 中目标渲染器的 `alpha_is_luminance` 设置控制（默认 true；随包配置中禁用的渲染器会在扫描前直接跳过并写 DEBUG 日志）。新开启的节点记 INFO，已开启的记 DEBUG，写入失败记为非关键 WARN issue。修改共享 `file` 节点可能影响使用其 alpha 的其他材质；从带 `metallic_model` 的源材质跨渲染器转换时会跳过该修复，以免改动共享源贴图。

<a id="material-builder"></a>
## 2. Material Builder（材质构建）

![Material Builder 标签页](../images/materialBuilder_tab.webp)

**Material Builder** 根据贴图路径，为选定的目标材质类型构建完整的 PBR 材质网络。

### 控件

- **名称输入框**作为材质基础名称，默认值为 `Material`（来自 `config/builder_naming.json`）。
- 通道按组排列。每行有复选框、路径输入框和 `...` 浏览按钮，浏览窗口支持图片文件（`*.png *.jpg *.jpeg *.exr *.tif *.tiff *.tx *.hdr` 或全部文件）：

| 分组 | 通道控件 | 通用属性 | 默认状态 / 选项 |
|---|---|---|---|
| **Color Channels** | **Color:** | `baseColor` | 默认勾选 |
| **Color Channels** | **SSS:** | `subsurfaceColor` | 默认未勾选 |
| **Color Channels** | **Emission:** | `emissionColor` | 默认未勾选 |
| **Color Channels** | **Transmission:** | `transmissionColor` | 默认未勾选 |
| **Color Channels** | **Reflection:** | `specularColor` | 默认未勾选 |
| **Color Channels** | **Sheen:** | `fuzzColor` | 默认未勾选 |
| **Scalar Channels** | **Roughness:** | `specularRoughness` | 默认勾选；选项 **Glossiness (Invert)** 默认未勾选 |
| **Scalar Channels** | **Metallic:** | `metallic` | 默认未勾选 |
| **Scalar Channels** | **Opacity:** | `opacity` | 默认未勾选 |
| **Geometry Channels** | **Normal/Bump:** | `normal_bump` | 默认勾选；选项 **Normal (Uncheck for Bump)** 默认勾选 |
| **Geometry Channels** | **Displacement:** | `displacementTexture` | 默认未勾选 |

- 取消勾选某行会把该通道排除在构建之外。勾选但路径留空仍会构建对应通道链（输入框占位提示会创建未指派贴图的节点）。
- **Add To Quick Select Set** 默认勾选，会创建名为 `QS_<材质节点名>` 的快速选择集，包含本次构建创建的全部节点。**Use Full Builder Pipeline** 默认勾选；它影响哪些通道见下文。
- 材质类型下拉框与 Converter 标签页一样由 `config/material/` 填充。点击 **BUILD** 开始构建。操作运行期间，按钮、目标列表、名称和选项控件都会被禁用。

### 构建行为

- 如果材质配置声明了插件且尚未加载，会先加载；加载失败会停止构建并弹出错误窗口。
- 节点命名与前后缀来自 `config/builder_naming.json`（材质 `M_`、`place2dTexture` `p2d_`、`file` `tex_`、layeredTexture `lyr_`、ramp `ramp_`、颜色校正 `cc_`、凹凸/法线/置换辅助节点及 `_color`、`_rough`、`_sss`、`_nrm`、`_disp` 等通道后缀）。名称冲突时 Maya 可能自动 uniquify。构建器创建材质及其 `<material>SG` 着色引擎，把配置的材质输出属性（默认 `outColor`）连接到 SG 上的渲染器表面插槽（插槽存在于 SG 时使用，否则回退到标准 `surfaceShader` 并记 WARN），置换节点也同样接到渲染器的置换插槽或标准插槽。
- 通道构建前会先应用材质级前置条件，失败则中止构建。配置声明的通道级 builder 前置条件也会应用（例如为构建的 SSS 通道开启对应渲染器的 SSS 模式），失败会记录为构建 issue。
- **完整流程与直连。**
  - **颜色通道**（Color、SSS、Emission、Transmission、Reflection、Sheen）：目标存在默认 CC 配置且 **Use Full Builder Pipeline** 开启时，链路为 `file -> 目标默认 CC -> layeredTexture -> 材质属性`；关闭完整流程或目标渲染器没有 CC 配置时，贴图直接连到材质属性。连接后若材质为通道映射了权重属性，会把该权重设为 1。
  - **Roughness**：读取 `file.outAlpha`，始终开启 `alphaIsLuminance`，并且是标量通道中唯一受 **Use Full Builder Pipeline** 影响的一项。开启时链路经过 Maya `ramp`（`file.outAlpha -> ramp.vCoord -> 材质属性`），停靠点按 `builder_naming.json` 的 `ramp_stops` 写入（随包默认黑到白；无效或写入失败会成为构建 issue）；关闭时直接连接。**Glossiness (Invert)** 把粗糙度输入标记为 glossiness 并传递反转选项（在 file 节点存在 `invert` 属性时写入）。
  - **Metallic 与 Opacity** 始终直连，不使用完整流程。Opacity 在某些材质上是颜色属性，标量连接需要时会回退使用 `outColor`。
  - **Normal/Bump**：**Normal (Uncheck for Bump)** 勾选时构建法线，取消勾选时构建凹凸。链路与默认强度来自 `config/bumpNormal.json`，映射可以是独立节点或材质自身属性，贴图连接来源由 `file_source` 指定（随包配置中凹凸使用 `outAlpha`、法线使用 `outColor`）。Builder 构建的是切线空间法线（它没有法线空间开关）。
  - **Displacement**：使用材质的置换配置（原生 `displacementShader` 或渲染器真实置换节点）。开启完整流程时贴图先经过 `layeredTexture`；关闭时直接连到置换节点映射的输入。置换节点连接到 SG 的置换插槽（存在专用插槽时用专用插槽，否则用标准插槽）。
- **金属度近似。** 材质配置声明 `metallic_model` 时（随包配置为 `PxrSurface` 声明），metallic 输入由该模型处理，不直接走标量链。缺失 metallic 输入默认 `m = 0`；metallic 贴图通过 `outColorR` 驱动模型，并与基础色一起处理。每次近似、未消费的贴图和模型问题都会作为 WARN issue 写入构建结果。不创建补偿节点，也不修改源文件或共享属性。
- **issue 与失败。** 缺少目标映射、缺少凹凸/法线或置换配置、缺少 builder 前置条件、ramp 停靠点无效以及不支持的输入都会记录为 SKIP/WARN 并加入构建 issue，不会被静默跳过。带 issue 完成构建时会显示警告横幅和 WARN 日志；无法创建材质或加载插件的构建会弹出错误窗口并记录失败。成功时选中新建材质。单次 Material Builder 构建是一个 Undo 步骤。

<a id="batch-builder"></a>
## 3. Batch Builder（批量构建）

![Batch Builder 标签页](../images/batchBuilder_tab.webp)

**Batch Builder** 按文件名扫描贴图目录、把贴图归组为材质、允许复核和修改决定，并使用 Material Builder 的通道链构建材质。

### 布局与选项

- **Texture Directory**：路径输入框、**Browse...**、**Scan Directory**，以及三个默认均未勾选的复选框：**Include Subfolders**、**Separate by Directory**、**Group Resolution Variants**。
- **Build Options**：**Target Material** 下拉框、**Use Full Builder Pipeline**（默认勾选）、**Add To Quick Select Set**（默认勾选）、**Skip Materials With Conflicts**（默认未勾选）。
- **Custom Channel Names**：默认折叠，详见下文“Custom Channel Names（自定义通道名）”一节。
- 过期预览提示、**Build All** 和 **Build Selected** 按钮、进度条、**Texture / Material List** 表格及筛选，以及 **Materials to Build** 汇总列表。

### 扫描规则

- 选择已存在的目录后点击 **Scan Directory**。目录无效时会记录警告且不扫描。扫描器只读取文件名，不读取图片元数据或像素。支持的扩展名与忽略关键词来自 `config/texture_channels.json`（随包扩展名：`.png`、`.jpg`、`.jpeg`、`.exr`、`.tif`、`.tiff`、`.tx`、`.hdr`）；其他扩展名的文件被忽略。规范化文件名 token 命中忽略关键词（例如 `preview`、`thumb`、`demo`、`render`、`swatch`、`teaser`、`gross`、`hires`、`flat`、`clay`、`sphere`、`cube`、`donut`、`icon`、`logo`）的文件会被整个跳过，不计入 unparsed；`page` 有意不在忽略关键词中。
- **文件名匹配**与 Colorspace 标签页共用：`-`、空格和括号都作为分隔符；别名按最长优先尝试。匹配规则为：完整 token 相等（`_col` 命中 `col`）；别名加粘连数字后缀（`d100 -> d`、`nrm16 -> nrm`、`rough4k -> rough`）；4 个及以上字符的别名可在非字母数字边界允许下划线间断匹配（`met_allic -> metallic`）；3 个及以下字符的别名只匹配完整 token（`school` 永远不会命中 `col`）。所有命中的通道标记都会从文件名主干中移除，剩余名称清理为下划线连接；结果为空时使用 `Material`。文件名含多个标记时（如 `..._s050-g025`），所有识别到的标记都会移除，使其仍留在同一套材质中。
- **整套共有后缀检测。** 在每个扫描目录内，某别名 token 若出现在至少 60% 的贴图文件且至少 3 个文件中，会被视为整套文件的属性，而非单个文件的通道证据，同时从材质名中剔除。如果忽略这些共有 token 后该目录没有任何文件能解析出通道，则该目录回退到不启用自动共有 token 过滤的解析方式；手动 **Ignore** 条目始终生效。勾选 **Include Subfolders** 时会分别独立扫描每个子目录（因此共有 token 判定按目录进行），然后合并结果。
- **分组选项。** 默认跨目录合并同名材质。勾选 **Separate by Directory** 会保持不同目录的分组独立，并为重名生成可编辑的目录派生名称（取最短的唯一尾部目录前缀；仍有冲突时添加数字后缀）。勾选 **Group Resolution Variants** 会从分组名称中移除 `_2K`、`2K` 等已识别的分辨率标记，使 `rock_BaseColor_2K` 与 `rock_BaseColor_4K` 这类文件归入同一材质；不勾选时它们保持独立。候选文件的路径和文件名本身永不改变。
- **候选质量与冲突。** 同一通道的候选按文件名标记排序：先比较声明的位深，再比较声明的分辨率，再比较通道优先级，最后按稳定的文件名顺序。位深可从粘连别名（`nrm16`、`disp16`）、显式 `16bit` 或 `16 bit` 识别，裸数字 token 只有在 **Standalone bit-depth tokens** 中声明后才计入（只接受 8、16、32）；`004`、`45` 这类资产编号永远不作为质量依据，未声明的 `_16` 会留在材质名中。分辨率标记如 `2k`、`4k`。随包配置的通道优先级使 **Roughness** 优先于 **Glossiness**、**Normal** 优先于 **Bump**（当两者映射到同一材质属性时）。完全相同时按稳定文件名顺序保留较早的文件。重复通道保留一个 **Recommended** 文件，其余文件显示为 **Alternative**；所有候选都保留在表格中可见。

### 表格、筛选与决定

- **Texture / Material List** 表格有 **Material**、**Channel**、**File**、**Decision** 四列。点击表头可排序，支持多行选择。悬停提示显示材质构建名、通道信息（反相、normal/bump 模式、原始命中别名、文件名位深/分辨率）、完整文件路径，以及推荐原因（位深、分辨率、通道优先级或确定性文件名顺序）。
- Decision 值包括：**Auto**（通道只有一个候选）、**Recommended**（未解决通道的自动推荐）、**Alternative**（其他候选或未选中的备选）、**Selected**（已用 **Use This Texture** 确认）、**Ignored**、**Unparsed**（文件名未命中任何通道）和 **Missing File**（构建时选中的路径已不存在）。行背景色区分推荐/保留的冲突、备选/丢弃的冲突、unparsed、ignored 与丢失文件。
- 筛选按钮显示 **All**、**Unresolved N**、**Unparsed N**、**Edited N**。**Unresolved** 统计存在多个候选但尚未确认选择的通道数；**Unparsed** 统计未被忽略的 unparsed 文件数；**Edited** 统计受手动决定影响的行数。搜索框按材质、构建名、通道、文件路径、文件名和决定过滤。汇总行显示分组数、未解决通道数和 unparsed 文件数。筛选和搜索只改变显示哪些行，不改变决定，也不限制 **Build All** 的构建范围。

### 编辑操作

下列编辑操作都只作用于当前扫描结果，记录在扫描模型中，不进入 Maya 撤销历史。

- **Use This Texture** 把选中行确认为该通道的选择。必须只选中一个未被忽略且已解析出通道的候选行。选择 **Glossiness** 候选会带走反相选项，选择 **Normal** 或 **Bump** 候选会带走对应模式；切换到 **Roughness** 或另一种几何模式会清除对应选项。确认后即使还有其他候选，通道也会变为已解决。
- **Assign Channel…** 把选中的一个未被忽略的文件移到已有材质组或 **(New Group)**，并指派到某个已配置通道。指派通道会应用该通道选项（例如 Glossiness 的 invert、Normal/Bump 的 mode）。为 unparsed 文件指派通道后它才可被使用。把文件移到新的或不同的通道组时，目标通道原有的确认可能被清除，存在多个候选时需重新确认。
- **Ignore** 把选中文件移出考虑范围和构建；被忽略文件已有的显式确认会被清除。**Restore** 把 ignored 文件恢复回候选池。
- **Reset Channel** 清除选中已解析行对应通道的手动确认，恢复自动推荐；存在多个候选的通道会重新变为未解决。
- **Rename Material** 修改选中材质组的构建名。名称必须非空，且不能与其他材质组名称重复（大小写不敏感），因此无法通过重命名合并材质。
- **Open File Location** 打开选中文件行所在的系统文件夹。文件已不存在时会记录错误并显示警告横幅。
- **Undo Edit** 逐步撤销当前扫描模型中的手动编辑，支持多级；它不是 Maya 场景 Undo，也没有重做命令。
- 表格右键菜单提供 **Use This Texture**、**Assign Channel…**、**Ignore**、**Restore**、**Reset Channel**、**Rename Material** 和 **Open File Location**。

修改目录、扫描复选框或 **Custom Channel Names** 文本会让已有预览变为过期：提示显示 `Preview is stale - rescan to refresh.`，并在重新扫描前禁用 **Build All** / **Build Selected**。当前预览有手动编辑时重新扫描会弹出确认，默认按钮为 **Cancel**；点击 **Discard Edits** 才丢弃编辑并重新扫描。Custom Channel Names 的 **Clear** 会重置面板和共享的会话覆盖，并使预览过期。

### Custom Channel Names（自定义通道名）

**Custom Channel Names** 位于 **Build Options** 下方，默认折叠。展开后显示提示行、`Ignore =` 输入框、**Standalone bit-depth tokens** 输入框、按通道类型并排的三列编辑器——**Color**（随包配置中的 `BaseColor`、`Transmission`、`Reflection`、`SheenColor`、`TranslucencyColor`、`ScatteringColor`、`Emission`）、**Scalar**（`Roughness`、`Glossiness`、`Metallic`、`Opacity`）和 **Geometry**（`Normal`、`Bump`、`Displacement`）——以及 **Clear** 按钮。通道列表由 `config/texture_channels.json` 生成，因此完全由配置驱动。

语法：

| 写法 | 含义 |
|---|---|
| `BaseColor = d, skin` | 本次会话中该通道只使用这些词匹配，替换 `texture_channels.json` 中的别名列表 |
| `BaseColor =`（留空） | 沿用 `texture_channels.json` 中的别名 |
| `Ignore = g, metalness` | 这些 token 永不当作通道标记，并从材质名中剔除 |
| `# ...` | 注释，可整行或行尾 |

- 通道名大小写不敏感（`basecolor` 等同 `BaseColor`）。单词用逗号分隔；逗号前后空格、空项和尾随逗号会被忽略。token 通过转小写并移除连字符和空格规范化，匹配规则与配置的别名完全一致。
- 未知通道键会显示在状态行（`unknown channel: ...`），不会创建通道。状态行还汇总覆盖项数量和 Ignore 数量；无覆盖时显示 `all channels follow texture_channels.json`。覆盖仅限当前会话，不写入磁盘。
- 点击 **Scan Directory** 时覆盖生效并重建扫描器。**Clear** 会立即重置面板和共享会话覆盖。**Colorspace** 标签页通过同一个 `ConfigLoader` 读取这些覆盖，并在匹配前刷新其 name driver，因此应用扫描或清除后两个标签页始终一致。
- **Standalone bit-depth tokens** 接受逗号或空格分隔的数字，只使用 8、16、32。声明后的数值会把 `_16` 这类裸 token 当作位深标记用于质量排序，并从分组名称中移除。粘连 token（`nrm16`）和显式 `16bit` 无需该字段即可识别。

**匹配规则**（与配置别名完全相同）：

1. **token 相等**：`_d` 命中 `d`。
2. **词加粘连数字**：`d100 -> d`、`s050 -> s`、`b005 -> b`、`nrm16 -> nrm`、`rough4k -> rough`。
3. **长词（4 个及以上字符）跨下划线**：`met_allic -> metallic`。
4. 短词（3 个及以下字符）只匹配完整 token，因此 `school` 永远不会命中 `col`。

**每个“字母 + 数字” token 都要有归宿。** 文件名里每个像 `d100`、`s050`、`g025`、`b005`、`r100`、`p050` 的 token，要么落在通道行里，要么落在 **Ignore** 里。漏掉的那个会留在材质名中，可能把一套贴图拆成多个材质。例如（`-` 是分隔符，所以 `s050-g025` 是两个 token）：

```text
concrete-45_d100.jpg        -> BaseColor
concrete-45_b010.jpg        -> Bump
concrete-45_s050-g025.jpg   -> s050 与 g025 都需要处理
```

| 面板写法 | `concrete-45_s050-g025.jpg` 的材质名 |
|---|---|
| `Glossiness = s` | `concrete_45_g025` — 有残留 |
| `Glossiness = g` | `concrete_45_s050` — 有残留 |
| `Glossiness = s, g` | `concrete_45` — 正确 |
| `Glossiness = s` 加 `Ignore = g` | `concrete_45` — 正确 |

**为什么单字母由用户自行填写。** 单字母如 `d`、`b`、`s`、`g` 没有内置表，因为它们的含义因贴图库而异（`_r` 在一个库中可能是 reflection，在另一个库中可能是 roughness），且不同库使用不同后缀形态（`_top`、`_front`、`(g000)`）。写进面板后，它们就是普通别名：

- 在文件名任意位置都能匹配，因此 `concrete-52_b005_top.jpg`、`concrete-05_s100-(g000).jpg` 也能识别。
- 没有内置防误报机制：`g1.png` 或 hash 名里孤立的 `_g` 会被识别成通道，除非把它加入 **Ignore**（`Ignore = g` 同时匹配 `g` 和 `g025` 这类粘连形式）。

**与自动规则的关系：** 面板之外，扫描器自动把“整套文件共有”的别名 token（至少 3 个文件中、覆盖至少 60%，例如整套都以 `_METALNESS` 结尾）当作整套后缀，并从材质名中剔除。**Ignore** 是它的人工对应项且优先；如果自动忽略会导致该目录没有任何文件名能解析，目录会回退到不启用自动过滤的方式，同时保留手动条目。

### Materials to Build 与构建

- **Materials to Build** 报告将创建多少个材质以及部分材质被省略的原因。每一项显示构建名、通道数、将采用推荐项的未解决通道、反相/模式提示，以及选中通道声明了不同分辨率时的混合分辨率警告。空组（所有候选被忽略或没有通道）会被省略。
- **Skip Materials With Conflicts** 会跳过仍有任何未解决通道的材质组；它不改变扫描结果，切换时会更新 **Materials to Build** 列表。未勾选时，未解决通道会自动使用推荐项构建，日志和成功横幅会报告采用了多少个推荐贴图。
- **Build All** 构建当前计划中的全部分组；**Build Selected** 只构建表格中有选中行的材质组。构建前计划会检查选中的文件：选中的文件缺失时，对应行标记为 **Missing File**，只跳过受影响的材质，绝不会用其他候选代替。未勾选跳过冲突时，未解决冲突采用推荐项；因冲突、文件缺失或空通道被跳过的分组都会连数量写入日志。
- 构建使用与 Material Builder 相同的 **Target Material**、**Use Full Builder Pipeline** 与 **Add To Quick Select Set** 设置，支持的通道与问题上报也一致。进度条跟踪批量进度；整批在一个 Maya Undo chunk 中运行，单个材质失败不会中断其余材质。完成后日志汇总数量与 issue；视口横幅按失败、存在问题、成功（以及采用推荐项数量）的顺序报告。同一材质内通道分辨率混合会记为 WARN，但不会阻止构建。

<a id="colorspace"></a>
## 4. Colorspace（色彩空间）

![Colorspace 标签页](../images/colorSpace_tab.webp)

**Colorspace** 标签页是场景 `file` 节点贴图色彩空间匹配与指派的唯一 UI 入口。Node Tools 不提供色彩空间操作。

### Scene File Nodes 表格

- **Refresh** 扫描场景中的所有 `file` 节点并评估自动匹配，不修改场景。表格列为 **File Node**、**File Path**、**Colorspace**（当前值）、**Prematch Colorspace**（建议值）和 **Diagnostic**（匹配状态与说明，例如 `CONFLICT: filename -> srgb, channel -> raw`）。
- 非 `MATCHED` 行会高亮。**Diagnostic** 列按问题严重度排序——`CONFLICT`、`AMBIGUOUS`、`INVALID`、`UNMATCHED`、`MATCHED`——而非字母序。通道证据不完整时，诊断会追加 `[channel evidence incomplete]`。
- 状态行按严重度顺序汇总各状态数量。表格最多显示 5000 行，只显示前部行时状态行会提示；**Apply All Matched** 仍会基于完整扫描结果评估所有匹配。
- 选中表格行会把 Maya 选择同步到对应的 `file` 节点（替换选择）；取消行选择会清空 Maya 选择。点击 Refresh 不改变 Maya 选择。

### 自动匹配

两个独立驱动共同评估每个 file 节点：

- **Name Driver** 使用与 Batch Builder 相同的 `ChannelMatcher` 规则和别名匹配文件名主干，包括会话中的 **Custom Channel Names** 覆盖。命中通道的配置 `type` 映射到色彩空间角色：`color` 类型映射 `srgb`，其他所有类型映射 `raw`。出现多个不同角色时为 `AMBIGUOUS`；没有命中别名时无匹配。同一目录下被多数同级文件共有的别名 token（至少 3 个文件中覆盖至少 60%）会作为整套后缀忽略，不作为单文件证据；只有当该目录内没有任何文件名在不忽略自动共有 token 时才能解析，才会恢复自动忽略，而手动 **Ignore** token 始终生效。
- **Channel Driver** 对 file 节点的全部下游连接做广度优先追踪（深度上限 4，节点预算 1000；跳过 `file`、`place2dTexture` 和 Maya 记录容器），并把材质 shader 目标属性名与 `config/colorSpace.json` 的 `commonAttributeRoles` 以及从 `material/*.json` 扩展的关键词匹配。一个角色为匹配，多个角色为 `AMBIGUOUS`。追踪因深度、节点预算截断或读取错误时，证据标记为不完整。

合并后的状态：

| 状态 | 含义 |
|---|---|
| `MATCHED` | 两个驱动一致，或只有一个驱动匹配；角色解析到 Maya 当前可用的输入色彩空间，可应用。文件名证据完整时，即使通道证据不完整仍可保持 `MATCHED`，并带诊断后缀。 |
| `CONFLICT` | 文件名与通道驱动都匹配，但角色不一致。 |
| `AMBIGUOUS` | 任一驱动报告多个角色，或仅有通道匹配但证据不完整（需要人工确认）。 |
| `UNMATCHED` | 两个驱动都未找到角色。 |
| `INVALID` | 匹配到的角色无法解析为 Maya 当前输入色彩空间中的任何别名；读取失败也可能出现在诊断中。 |

`colorSpace.json` 把每个角色映射到有序的 Maya 色彩空间别名。解析时检查 Maya 色彩管理实际报告的输入色彩空间，取第一个可用的别名；绝不会静默回退到其他色彩空间。没有可用别名时状态为 `INVALID`。

### 应用与手动指派

- **Apply Selected** 只应用选中行中的 `MATCHED` 结果，其他状态被跳过。**Apply All Matched** 应用完整扫描中所有 `MATCHED` 结果。写入前会在实时场景、同级文件名、当前会话别名/忽略项和可用色彩空间基础上逐行重新匹配；若状态或建议色彩空间已变化，计入 `stale`，以带节点引用的 WARN 记录且不写入。写入在一个 Undo chunk 中设置 `file.colorSpace`，并原地更新 Colorspace 列；点击 **Refresh** 可重新计算全部诊断。非 `MATCHED` 状态永不自动应用。
- **Manual Colorspace Assignment** 可从下拉框选择 Maya 报告的任何色彩空间，再点击 **Apply to Selected File Nodes**。它只作用于选中行，并在一个 Undo chunk 中完成，不修改匹配规则或配置，日志记录成功/失败数量。必须已有选中行和非空色彩空间。
- **Set ignoreColorSpaceFileRules on All File Nodes** 在一个 Undo chunk 中把场景所有 `file` 节点的 `ignoreColorSpaceFileRules` 设为 1，选中所有 file 节点，并记录成功/失败数量。场景中没有 file 节点时会发出警告。

<a id="node-tools"></a>
## 5. Node Tools（节点工具）

![Node Tools 标签页](../images/nodeTools_tab.webp)

**Node Tools** 提供批量选择快捷操作和两个小型场景工具。色彩空间管理只在 Colorspace 标签页中。

### Select Nodes

- **Select All Materials (Exclude Default)** 通过 Maya 的 shader 节点类型选择所有材质节点，排除默认材质 `lambert1`、`standardSurface1`、`particleCloud1`。
- **Select All File Nodes** 选择所有 `file` 节点。
- **Select All Bump / Normal Nodes** 选择类型配置在 `bumpNormal.json` 各配置段中的所有节点。
- **Select All LayeredTexture** 选择所有 `layeredTexture` 节点。
- **Select All Color Correction Nodes** 选择类型配置在 `config/colorCorrection/` 下的所有节点。
- 每个按钮都会记录选中数量，或未找到时记录警告。选择操作会替换当前 Maya 选择。

### Shader Group Operations

- **Rename Selected SG** 查找与选中材质节点相连的着色引擎，并把每个重命名为 `<materialName>SG`。**Rename All SG (Exclude Default)** 对场景中所有非默认材质执行同样操作。如果目标名称已被其他着色引擎占用，会记录名称冲突并跳过该着色引擎；如果已经是目标名称，则保持不变。失败记录为警告。
- 选中非配置 PBR 类型的材质时，这些操作也可以重命名其着色引擎；它们不会修改材质网络。

### Texture Tools

- **Create File From P2D** 要求首个选中节点是 `place2dTexture`。它会创建一个启用色彩管理的 `file` 贴图节点，复制 2D 变换属性（coverage、translate frame、rotate frame、mirror U/V、stagger、wrap U/V、repeat UV、offset、rotate UV、noise UV），并连接 UV/过滤输出（`outUV -> uvCoord`、`outUvFilterSize -> uvFilterSize`）。新 file 节点会被选中，创建过程带节点引用写入日志。若当前选择不是 `place2dTexture` 会显示警告；连接失败记录为错误。

<a id="log"></a>
## 6. Log（日志与配置校验）

![Log 标签页](../images/log_tab.webp)

**Log** 把全局结构化日志查看器与配置校验合在一起。打开标签页或查看日志不会改变 Maya 选择。

### Config Validation

- **Config Validation** 区域说明：它会按实际 Maya 节点类型校验 JSON 属性拼写，并自动跳过未安装插件的渲染器。点击 **Validate All JSON Configs** 运行；校验期间按钮禁用，操作守卫会阻止其他标签页操作。
- 校验先对所有 JSON 配置运行离线结构与跨引用检查，包括渲染器注册表、重复 node_type、schema 字段和悬空引用。随后在插件可用时创建临时命名节点，检查材质 node_type 与映射属性、前置条件、反转开关、置换映射、金属度模型属性、凹凸/法线映射与额外节点，以及颜色校正的输入、输出、输出角色、遮罩、模式条件、参数属性和硬范围。临时校验节点最后会被删除。
- 渲染器插件未加载时会尝试加载；若加载失败，整个对应项分组标记为 `SKIP` 并跳过——缺少渲染器不会误报为拼写错误。空映射与 common 占位符同样是 SKIP，不是 ERROR。
- **Last run** 标签和日志显示 OK、ERROR、WARN、SKIP、INFO 及总检查数。校验完成时日志查看器会自动切换到 **Validation** 预设（来源 `ConfigValidator`）。SKIP 项也会说明它不属于错误。

### 日志查看器

- **Filter** 级别复选框：Error、Warn、Skip、Info 默认勾选；Ok 和 Debug 默认不勾选。不同级别有颜色区分，ERROR、WARN 和 OK 行加粗。
- **View** 预设：**All** 显示全部级别与来源；**Validation** 显示 `ConfigValidator` 来源的 Error/Warn/Skip/Info；**Errors Only** 显示所有来源的 Error 和 Warn。切换预设会更新复选框与来源选择，文本搜索保持原样。
- **Text** 按不区分大小写的方式在消息文本、来源和上下文值中过滤。**Source** 过滤到某个记录的来源（All Sources 恢复全部）。**Auto scroll** 勾选时在出现新记录时滚动到底部。**Clear Log** 只清空共享实时日志缓冲和查看器，不会删除磁盘上的历史报告；历史日志请由用户自行删除。**Copy** 把当前可见的过滤后行按脱敏后的 `timestamp [LEVEL] source context message` 文本复制到剪贴板。**Open Log Folder** 打开当前场景对应的日志目录（目录不存在时按需创建）。
- 表格列包括 Time、Level、Source、Context（`key=value`）和 Message。悬停提示包含完整日期时间、级别、来源、上下文和节点列表。状态行显示 `可见/总行数 shown`、记录被有界缓冲淘汰时的 dropped 数量与 critical 数量，以及缓冲容量（日志缓冲与 UI 模型均为 20000 条）。**内存与历史边界：** 实时 `Logger` 缓冲与 `LogModel` 保持 20,000 条上限；活动操作报告会话另行在内存中保留本次操作的全部记录，用于生成 `Detailed Log` 和 `Copy Full Report`，不受环形缓冲淘汰影响（超大操作会占用与日志量成比例的内存）。Converter 的最近一次报告快照在操作结束后保留正文和全文文本，更早历史仅保存在磁盘。
- Log 标签页可见时每 150 ms 轮询一次；标签页隐藏时日志继续写入有界缓冲，但表格暂停更新，切回时会补拉（落后超过一整个缓冲时用快照整体替换）。
- 右键点击带节点引用的日志行会显示 **Select Node: <名称>**（多个节点时为 **Select N Node(s)**），点击后在 Maya 中选中这些节点。没有节点引用的日志行不显示右键操作。节点引用是记录写入时的快照，选择前不会检查节点是否仍存在。

## 相关文档

- [安装、升级与手动卸载](../INSTALL_zh.md)
- [兼容性](COMPATIBILITY_zh.md)
- [转换参考](../reference/CONVERSION_zh.md)
- [颜色校正参考](../reference/COLOR_CORRECTION_zh.md)
- [配置参考](../reference/CONFIGURATION_zh.md)
- [材质验证报告](../verification/MATERIALS_zh.md)
- [颜色校正验证报告](../verification/COLOR_CORRECTION_zh.md)
- [架构](../development/ARCHITECTURE_zh.md)
- [测试](../development/TESTING_zh.md)
- [更新日志](../CHANGELOG_zh.md)
