# AGENTS.md — PBR 材质转换器

**数据流：`源材质属性 → [源 JSON 配置] → 通用格式 → [目标 JSON 配置] → 目标材质属性`**

## 按需查阅

- `docs/README_zh.md`（英文 `README.md`）— 项目概览与文档导航。
- `docs/guide/USER_GUIDE_zh.md` — 用户操作指南；Batch Builder、Custom Channel Names、Colorspace 等 UI 细节以此为准。
- `docs/guide/COMPATIBILITY_zh.md` — 兼容性与已知限制。
- `docs/reference/CONVERSION_zh.md` — 材质属性、凹凸/法线、置换、着色组接线与事务。
- `docs/reference/COLOR_CORRECTION_zh.md` — 颜色校正参数、模式、输出映射与网络替换。
- `docs/reference/CONFIGURATION_zh.md` — 材质 / `bumpNormal.json` / `colorCorrection/` 配置与验证；CC 配置见 [`#cc-node-config`](docs/reference/CONFIGURATION_zh.md#cc-node-config)。
- `docs/verification/COLOR_CORRECTION_zh.md` — 颜色校正转换的验证条件、方法、结果与适用范围；入口见 [颜色校正转换验证报告](docs/verification/COLOR_CORRECTION_zh.md)。
- `docs/verification/MATERIALS_zh.md` — 金属度近似、往返转换和实景资产验证。
- `docs/development/ARCHITECTURE_zh.md` — 架构与模块边界。
- `docs/development/TESTING_zh.md` — 测试布局、覆盖与运行方式。
- `docs/INSTALL_zh.md` / `docs/CHANGELOG_zh.md` — 安装升级与版本历史。

英文页面为 `README.md` 及 `docs/**/*.md` 中的对应配对文件，中文页面使用 `_zh.md` 后缀。本文件只保留硬约束、架构边界和高频陷阱；字段级细节、算法说明、UI 布局优先查上述文档，不要重复抄回本文件。

## 硬性规则

### 代码语言与文档命名

- **所有 Python 代码使用英文**：标识符、字符串字面量、注释、docstring、测试函数名与说明、日志/异常/断言消息；`.py` 中禁止中文字符。
- 中文只允许出现在面向用户中文文档：`docs/**/*_zh.md`、`AGENTS.md` 以及 `README.md` 的中文链接文字。
- 提交前自检：`git grep -nP '[\x{4e00}-\x{9fff}]' -- '*.py'` 必须无输出。

### 正式交付物与临时工作标识

- 任务优先级（如 `P0`、`P1`、`PX`、`P<n>`）、临时执行阶段（如 `Phase A`、`Stage 1`）、代理分工和内部工作编号只允许出现在 `opencode/` 等明确指定的临时工作目录中。本节可以引用这些标识作为反例。
- 正式交付物使用具体的功能、问题或测试名称，脱离任务清单、对话和开发顺序也应能读懂。范围包括文件及目录名、源代码及标识符、注释、docstring、UI、日志、异常、配置及数据字段、脚本、测试及夹具、断言消息、README、更新日志和中英文技术文档。
- 正式代码、脚本和测试不得依赖临时工作目录。正式文档不得引用临时路径、内部报告或本机绝对路径。长期保留的实验结论须整理为独立的双语技术文档，说明条件、方法、结果和适用范围，文档间使用稳定的相对链接。
- 按语义判断匹配项。保留具有独立技术含义的真实文件名、命令、链接、标准术语、数学记号、第三方 API、外部协议及用户提供的原始数据，不得为消除字面匹配而破坏语义或兼容性。
- 交付前检查正式目录的路径名及文件内容，包含未跟踪文件。发现遗留标识时按业务含义重命名，同步更新引用、测试及双语文档，核验链接并运行相关回归测试。

### 渲染器配置驱动

- **未经用户明确同意，禁止在 Python 业务代码中硬编码渲染器名称、类型名或专属分支。** 渲染器标识与渲染器级策略统一由 `config/renderers.json` 声明：合法标识、节点命名缩写 `short_name`、Alpha Is Luminance 策略 `alpha_is_luminance` 与 Maya 原生分组 `native`。`core/config/renderer_registry.py` 提供 schema 与 loader 共用的解析、默认值和校验；材质/CC 节点级 `plugin` 不进入注册表。注册表允许暂未被引用的条目；材质、CC、bumpNormal 引用未注册渲染器报 ERROR，原生分组可无材质且不能作为 `material.renderer`，非原生 CC/bumpNormal 段须有对应材质配置。在现有通用转换能力内新增渲染器只需注册条目并添加现有结构 JSON，无需改 Python；新增 Builder 通道策略、CC 编解码/算法或渲染器自带纹理节点等通用能力仍需改代码。新增材质类型只需在 `config/material/` 添加 JSON。

### Maya API 与节点铁律

- **材质转换禁止为匹配效果新增节点，允许效果妥协。** 允许目标材质和承担原节点职责的替换节点（如 Normal/Bump、Displacement、CC）。唯一额外豁免：V-Ray Glossiness 转 Roughness 时，源 `material.invert` 生效且 `specularRoughness`、`coatRoughness` 或 `fuzzRoughness` 有连接，可在对应目标插槽前各串入一个 Maya `reverse`。不得改 `file.invert`，不得在 Roughness 模式重复反转。发光、权重折叠和其他补偿仍禁止新增节点。
- 常量直接计算并写入目标属性；动态输入优先保留可用连接，不将当前帧烘成常量，不为补偿改写共享上游。无法准确表达时接受近似，逐材质记录 WARN 和 `issues`，说明未应用的换算或丢失的驱动。多轮往返须验证豁免节点不累积、其他效果匹配节点零新增。此规则适用于 Converter，Material Builder 和 Batch Builder 的原始建链不受影响。

- 全部使用 `maya.cmds`（plug 一律 `"node.attr"`），不依赖 pymel（Maya 2027 起不再支持）。
- **必须使用 `cmds.shadingNode(asShader=True)` 或 `cmds.shadingNode(asUtility=True)`**；禁止 `cmds.createNode()`（不会注册到 Hypershade）。
- JSON `node_type` 必须与 Maya 精确一致（区分大小写）。添加前可用 `cmds.createNode("...")` 临时验证确切类型名（验证后删除），不能用来创建最终节点。
- **旧节点永不删除**：转换后的材质/凹凸/CC/置换节点保留在场景中，仅从 shadingEngine 断开连接；不添加删除逻辑。
- 属性传递循环跳过 `normal_bump`、`displacementScale`、`displacementTexture`；永远不要从跳过列表移除。
- 置换配置 `node_type: "displacementShader"` 是**哨兵值**（把纹理直接连到 `SG.displacementShader`），不是真正的节点类型名；真正需要创建节点的类型（如 `RedshiftDisplacement`）才触发节点创建。Debug 校验会实际创建 `displacementShader` 节点校验属性。
- 节点命名缩写由 `config/renderers.json` 的 `short_name` 声明，缺省回退 renderer ID；消费方通过 `ConfigLoader.get_renderer_short_name(renderer)` 查询，禁止维护 Python 缩写表。材质 JSON 的 `material.short_name` 是转换后材质命名后缀，与渲染器节点缩写无关。

## 架构与模块边界

- `material_convert/core/` 分域：`config/`、`scene/`、`texture/`、`conversion/`、`builder/`、`colorspace/`、`reporting/`；根保留 `logger.py` 与五个公开入口（`ConfigLoader` / `MaterialConverter` / `node_utils` / `apply_prerequisites` / `apply_attr_prerequisites`，由 `core/__init__.py` 延迟加载）。子包 `__init__.py` 默认不导出子模块（仅 `colorspace/__init__.py` 延迟导出）；内部一律相对导入，不保留旧扁平路径转发。测试与外部脚本使用完整包名。
- 依赖方向由 `tests/test_core_architecture.py` 以 AST 守护：
  - `config` 无其他域依赖；
  - `scene` / `texture` 仅依赖 `config`；
  - `conversion` / `builder` 仅依赖 `config`、`scene`；
  - `colorspace` 仅依赖 `config`、`scene`、`texture`；
  - `reporting` 仅依赖 `conversion`、`builder` 的结果模型；
  - 各域均可用 `logger`；
  - `core` 禁止导入 UI，禁止使用顶层 `core` / `ui` 或绝对内部导入。
- 启动约定：`main.py` 通过 `importlib` 按路径加载 `material_convert` 包，使用独立执行作用域，禁止修改 `sys.path` 或接管其他工具顶层模块。旧 Shelf 可能没有 `__file__`、可能残留其他工具路径；只接受包含本项目专属包与配置的目录。重启先关闭旧窗口，操作进行中拒绝重载；只清理本项目拥有的 `material_convert` 包及子模块。
- 所有 UI 模块从 `material_convert.ui` 包统一导入 PySide 和 Maya 模块；PySide 版本探测集中在 `ui/__init__.py`：

```python
from .. import QtWidgets, QtCore, QtGui, cmds       # tabs
from . import QtWidgets, shiboken    # main_window.py
```

## 转换管线

### 调度与事务

- `core/conversion/converter.py`：`MaterialConverter` 接受可选 `logger`；`convert()` 返回 `ConversionResult`；`convert_all(..., on_progress=...)` 提供逐材质回调（core 不依赖 Qt，回调异常只记 WARN，不中断批次）。
- `_resolve_inverted_attrs()` 按源配置 `material.invert` 算出需反转的通用属性并传给属性转换器；读取失败按 glossiness 默认保守反转并记 WARN。
- **提交是事务性的**：先 `_snapshot_sg_wiring()` 记录每个 SG 的 `surfaceShader`/`displacementShader` 上游，返回 `(snapshot, unreadable)`，再依次提交 surface、置换。
  - 快照不完整（任一槽读取失败）时在改接前中止：`reason = "failed to snapshot shading engine wiring"`，不可读槽记入 `sg_failures`，`wired=0`，`converted=False`（材质已创建但未接线，结果计入 `unwired`），场景零改动。
  - 快照完整时任一提交失败 → `_restore_sg_wiring(snapshot, touched)` **只回滚本次实际改写过的 SG**（未改写的 SG 不误恢复、不制造假警报）；`result.restored`/`sg_failures`/`wired_before_rollback` 记录恢复情况，`converted=False`，绝不留下“一半新材质”的未报告场景。

### 结果模型与状态语义

- `core/conversion/results.py`：`ConversionResult`（`created`/`converted`/`wired`/`total_sgs`/`skipped`/`reason`/`sg_failures`/`restored`/`wired_before_rollback`/`rollback_failures`）+ `summarize_results()`。
- `core/builder/results.py`：Builder 的 `BuildResult`（`material`/`new_material`/`built`/`reason`/`issues`/`failures`）+ `summarize_build_results()`；各转换器共用 `TransferOutcome`（`ok`/`issues`/`critical`/`unsupported`，`bool(outcome) == ok`），纯 Python 可单测，core 与 UI 共用。
- 状态语义：
  - 创建成功但全部 SG 接线失败 = `unwired`（计入失败，场景仍渲染旧材质，绝不静默报成功）；判定为 `total_sgs > 0 and wired == 0 and bool(sg_failures)`，`summarize_results` **优先**判定它，否则批次日志的 `unwired` 计数恒为 0。
  - 按“任一失败即回滚”，`wired` 只会是 `0` 或 `total_sgs`；`partially_wired` 是**保留的模型能力、当前不可达**；回滚前成功接线数由 `wired_before_rollback` 保留并上报。
  - `total_sgs == 0` 的浮动材质不计入失败。
  - SG 枚举失败（`_find_shading_engines` 抛异常）在**创建目标材质之前**中止、设 `reason` 并计入失败。
  - 关键通道失败（前置条件 / CC 链 / bump-normal / displacement）设 `reason` 并计入失败；非关键通道失败与显式不支持（单个属性 / emission / alphaIsLuminance / reverse / 不支持的空间或目标无 CC 配置时的间接链）记入 `issues`（`converted` 仍 True，汇总计入 `with_issues`，`convert_all` 输出 WARN），绝不静默。

### 转换模块

- `attribute.py`：属性收集与传递 + 黑色颜色自动归零 + Alpha Is Luminance 自动开启（按目标配置实际属性名扫描、递归上游追踪、opacity 豁免；是否执行取目标渲染器在 `renderers.json` 的 `alpha_is_luminance`，缺省 `true`，Redshift 显式 `false` 跳过）+ 源属性反转（常量按 `1 - x` 计算，Glossiness 连接按上述豁免在 CC 传递后反转）。
- `bump.py`：凹凸/法线节点检测与转换（独立节点 / 共享类型 / 材质内嵌）。
- `displacement.py`：置换节点转换（Redshift ↔ 原生 `displacementShader`）；逐 shadingEngine 转换；一次性枚举源材质全部 SG 传入，源置换相同的 SG 复用同一目标节点。
- `cc.py` + `cc_mapping.py` + `cc_parameters.py`（后两者为纯 Python，可离线单测）：
  - 检测通过 `listHistory` 完成；`cc_mapping.py` 负责源模式匹配、读取状态/驱动检测、解码与增益/偏移合成、`accepts` 守卫、目标 `target_modes` 选择、编码与 `derived` 输出等；`cc_parameters.py` 定义通用参数契约、中性比较/float32 容差、读取状态与 `CCIssue`。细节见 `docs/reference/COLOR_CORRECTION_zh.md` 与 `docs/reference/CONFIGURATION_zh.md#cc-node-config`。
  - **原地替换 CC（跨渲染器）**：源链中任意深度的 CC（直连、经过中间节点、串联 CC）均原地替换为目标 CC；中间节点保留原位。目标 CC 接管源 CC 的上游输入（有连接则转移连接，无连接则复制常量 RGB 并回读验证），并将源 CC 的全部下游信号插槽重定向到新 CC——包括源材质、未选中但共享该 CC 的材质、中间节点、下游分支及精确输出插槽（如 `outAlpha`/分量）；断开被替换的旧连接（含旧 CC 输入），旧节点保留在场景。不复制中间节点或 CC，不插入 CC 补偿/辅助节点。**警告：这会改写原网络并影响共享该 CC 的未选中材质，转换前必须先保存场景。** 同渲染器转换直接复用既有 CC 链，不改写网络。
  - **输入与失败**：源 CC 配置输入有上游时连接该上游；无上游时读取源常量输入 RGB（含黑色与 Maya 嵌套 getAttr 形状）写入目标 CC 配置输入并回读验证。输入连接查询仅查入向，区分查询失败与未连接；输入查询/读取/写入/验证失败、目标模式切换失败、节点创建、关键接线失败均为 critical（上报并阻止 SG 提交，失败目标 CC 不进入复用缓存）。
  - 按 `when` 顺序写入并回读验证目标模式开关；按目标 `params` 顺序写入参数（重复增益映射先写其他路径原始中性值再写选中项），并回读/范围核对——写入或回读问题通常仅记 WARN `issues`，保留可用接线，不放弃提交；**例外**：同一原生 CC 的 `derived` 参数组写入/回读失败会尝试恢复，恢复无法确认时记 critical `recovery_failed` 并阻止 SG 提交（见 `docs/reference/COLOR_CORRECTION_zh.md`）。
  - 同一批次内共享源 CC 只转换一次并在后续材质中复用；按 `(源 CC 节点, 目标渲染器, 参数或开关, 原因码)` 在材质内去重，`begin_material()` 清空材质级问题缓存但保留批次复用，`reset()` / `end_batch()` 清空复用与问题缓存。未验证/仅检测映射由 `writable: false` 控制：源侧非中性值报告且不进入通用参数，目标侧永不写入。
  - **批处理事务**：每个材质独立开启 CC 边事务；该材质转换失败或 SG 提交失败时，回滚本次已改写的 CC 重定向与旧输入断开，回滚失败记入 `ConversionResult.rollback_failures`、`reason` 与 ERROR 日志；之前已成功转换的材质保持不变。整个批次包裹在单个 Maya Undo chunk 中，一次 Ctrl+Z 撤销整批。
- `core/scene/node_utils.py`：模块级函数，包内用 `from ..scene import node_utils` 调用 `node_utils.xxx()`（公共入口仍可从 `material_convert.core import node_utils` 导入）。节点识别/创建函数（`identify_node_type`/`create_cc_node`/`create_target_material`）接受可选 `logger`，调用方传入实例 logger，缺省回落 `get_logger()`。CC 原始访问只保留 `cc_attribute_exists`/`read_cc_raw_attr`/`is_cc_attr_driven`/`set_cc_raw_attr`/`get_cc_input_plug`（仅入向查询），不含编解码或模式逻辑。

### 性能缓存

- `BumpConverter.reset_index()` 清空批次索引（`file` 节点列表、bump/normal 节点列表），生命周期 = 一次 `convert_all` 或一次独立 `convert`（由 `MaterialConverter._in_batch` 控制）；`TextureScanner` 初始化时预编译并排序 alias 表。
- 跨操作长期缓存**禁止**（节点改名/删除/重连会失效）。

## Builder 与批处理

### MaterialBuilder 与配置

- `core/builder/material_builder.py`：`MaterialBuilder.build(node_type, ...)` 从纹理路径组装材质网络（不含 `use_nrm`/`use_disp`：normal/bump 模式由 `channel_options` 推导、缺省 normal，置换由 `input_paths` 是否含 `displacementTexture` 决定）。`build()` 包裹 `undoInfo` open/close（实际在 `_build()`），单次构建一步撤销；`BatchBuilder` 外层 chunk 与之嵌套合并。`core/builder/context.py` 负责命名/建节点并持有 `config`。
- **Builder 复用 Convert 配置体系**：`config/material/*.json` 的 `node_type`/`plugin`/属性映射 + `bumpNormal.json` + `config/colorCorrection/`（经 `cc_target_by_renderer` 取默认目标的 `node_type`/`input`/`output`），另加 `config/builder_naming.json`（命名约定 + `ramp_stops` 完整链 ramp 黑→白停靠点）。
- 完整链 ramp 配置失败（无效/缺失 `ramp_stops`、停靠点写入失败）记入 `last_build_issues`（非关键 issue，构建结果 `with_issues`），绝不静默报成功。
- `material.builder_prerequisites` 声明 Builder 专用**逐通道**前置开关，由 `core/scene/prerequisites.py:apply_prerequisite_dict()` 消费。V-Ray `translucencyMode = 6` 启用新版 SSS；`sssOn` 是 Legacy SSS 开关（UI 默认隐藏，置 1 会隐藏/忽略 `translucencyAmount`），**不是**通用 SSS 总开关。禁止在 Python 中硬编码渲染器属性名；`material.output`（缺省 `outColor`）声明材质输出属性；渲染器级注册信息由 `config/renderers.json` 管理，新增材质仍自动出现在 Builder 下拉框。
- 手动/批量数据、内部建链一律使用通用属性名（如 `baseColor`、`specularRoughness`）；颜色通道权重属性由 `color_weight_pairs` 推导，禁止在 `MaterialBuilder` 维护重复字典。
- **Builder 可扩展边界**：Convert 可由属性 JSON 扩展，但 Builder 只支持已实现通道策略（`color`、`float`、`roughness`、`normal_bump`、`displacement`）。颜色通道经 `_build_color_chain(common_attr, name_key, ...)` 参数化构建；标量通道（roughness/metallic/opacity）经 `_build_scalar_chain(...)` 构建，`use_full_chain` 为**必填**参数且**只作用于 `specularRoughness`**：`metallic`/`opacity` 显式传 `False` 恒直连、不插 ramp。新增“普通属性”仍需在 `MaterialBuilder` 添加或扩展 Python 建链函数，不能仅靠 JSON 配置。

### Batch Builder、通道解析与文件名匹配

- `core/texture/scanner.py` 读取 `config/texture_channels.json`，按文件名解析通道、按材质名分组；文件名匹配委托 `core/texture/filename_match.py`。`core/builder/batch_builder.py` 中，`build_material` 将扫描结果按规范通用属性名传给 `MaterialBuilder`；`build_all(..., on_progress=...)` 负责 undo chunk、逐材质失败隔离、回调异常防护与汇总日志，返回 `BuildResult` 列表；`ui/tabs/batch_builder_tab.py` 只做选择过滤、进度条与结果展示。
- Include Subfolders 勾选后调用 `scan(directory, recursive=True)`，逐子目录独立扫描（共有关键词判定按目录进行）再合并结果；其余选项以 `docs/guide/USER_GUIDE_zh.md` 为准。
- `filename_match.py` 是文件名匹配的单一实现（`normalize_stem` / `find_alias` / `quality_key` / `shared_keywords` / `ChannelMatcher`），由 Batch Builder 扫描器与 Colorspace 的 Name Driver 共用；`ChannelMatcher.matches_normalized()` 返回**全部**命中通道（最长别名优先）。
- 匹配采用长别名优先 + token 匹配 + `别名+数字`（`nrm16`→`nrm`、`disp16`→`disp`、`rough4k`→`rough`）+ 忽略下划线子串（带边界检查），避免 `met`/`metal` 等短词误触。
- 目录级判别：某**别名 token** 出现在 ≥60% 文件且目录贴图文件 ≥3 个（如整套 `_METALNESS` 结尾）时视为**整套共有后缀**，匹配时忽略并从材质名剔除；忽略后若没有任何文件能解析出通道，整目录回退到不过滤的原始行为。只有别名 token 参与判定，资源名永不剥离。
- 重复通道与材质名：比较键为 `(位深/分辨率, priority, 文件名字典序)`；平手保留字典序第一个，被丢弃候选计入 `conflicts`。`priority` 示例：`Roughness(1) > Glossiness(0)`、`Normal(1) > Bump(0)`。文件名里所有命中的通道标记都从材质名剔除，`(`/`)` 也作分隔符（`s100-(g000)` -> 独立 token `g000`）。
- `ignore_keywords` 命中的文件直接跳过（不进 materials 也不进 unparsed），故意不含 `page`。单字母 `d`/`b`/`s`/`g` 等没有内置表；写进 Custom Channel Names 面板后就是普通别名（任意位置、支持“字母+数字”）。
- **会话级自定义通道名**：Batch Builder 的 "Custom Channel Names"（默认折叠）展开为首行 `Ignore` + 三列（Color / Scalar / Geometry，按 `texture_channels.json` 的 `type` 分组），通道名大小写不敏感；填了的行替换该通道别名，空行沿用 config；`Ignore = tok1, tok2` 标为永不当作通道标记；`#` 为注释。不落盘，Scan 时经 `config.set_session_overrides()` 应用并重建 `TextureScanner(extra_aliases=..., extra_ignores=...)`；Colorspace 经同一 `ConfigLoader` + `ColorSpaceMatcher.reload_name_driver()` 同步生效。

## 配置、校验与色彩空间

### ConfigLoader 与配置校验

- `core/config/loader.py` 读取 JSON 并提供查询方法；先加载 `renderers.json` 注册表。注册表缺失/损坏记录 ERROR 且不发布材质、bumpNormal、CC 配置，非渲染器配置仍加载；未注册或原生 renderer 的材质、未注册/无对应材质/未注册 renderer 的 bumpNormal 段与 CC 不发布（CC 仍整目录原子拒绝）。`MainWindow` 创建唯一实例并注入 `BuilderContext` / `ConverterTab` / `ColorspaceTab` / `NodeToolsTab`，其余组件经 `ctx.config` 共享。按文件名排序加载；重复 `node_type` 保留首个并记 ERROR；校验失败整目录拒绝，不发布半成品。
- `core/config/schema.py`：纯 Python 离线结构校验（`renderers.json` 注册表与渲染器成员/跨引用、必需/未知字段与类型、重复 `node_type`、各段/`prerequisites`/`invert`/`extra_nodes` 结构、`normal_space` 值域、CC 公共参数/模式唯一性/编码与算法组合/编码类型推导/范围/`writable`/`target_modes`/唯一默认目标、`builder_naming` 数组长度），返回带 `filename`/`field_path` 的 `ConfigIssue`。注册表根错误不产生级联 unknown renderer；独立 CC 目录校验不依赖注册表或材质配置。
- `core/config/validator.py`：`validate_all()` 先跑离线校验，再用临时节点校验 Maya 实体（`node_type` 与属性拼写/类型/枚举/硬范围），结束清理。插件加载检测用 `pluginInfo(loaded)` + `loadPlugin`；加载失败（未安装/不兼容）时整组标记 SKIP 并跳过，绝不产生 ERROR/WARN；SKIP 计入 summary 的 skip 数，不计入失败数。
- `ui/tabs/log_tab.py`：Log 标签页顶部 Config Validation 控件 + 全局 `LogViewer`，共用同一日志表。

### 材质 JSON 与 bumpNormal

- 材质 JSON 的 `material` 块必须含 `node_type`、`uiPanel_display_name`（UI 下拉框名称）、`renderer`（须在 `config/renderers.json` 注册且不能是 `native` 分组；转换逻辑识别归属）、`plugin`（可选，保留在材质级）和属性映射。新增材质类型只需在 `config/material/` 添加 JSON；新增渲染器先注册条目并按 [CONFIGURATION](docs/reference/CONFIGURATION_zh.md) 添加材质及其他可选配置；源属性以 glossiness（roughness 反值）存储时另配 `material.invert` 条件反转。

- `bumpNormal.json` 的字段表、模式值、`normal_space`、`common` 兜底规则、`normal.extra_nodes`（内嵌路径 `path`，继承 `file_source` 且不在 extra 重复声明，复用 `place2dTexture`/命名规则）详见 `docs/reference/CONFIGURATION_zh.md`。**新增字段必须接入消费代码**，禁止添加无消费方的键。`extra_nodes` 中 `path` 为空按跳过（不计失败）；关键物化失败（建 `file`、写 `fileTextureName`、任一 `place2dTexture → file` 连接失败）记 ERROR 并让整个材质转换失败，新建节点保留在场景。
- 已知扩展点（未实施）：`MaterialBuilder.make_tex` 固定创建 Maya `file` + p2d；未来若需渲染器自带 tex node，bump/normal 段需增加可选 `texture_node`（默认 `"file"`）/`texture_path_attr`（`"fileTextureName"`）/`texture_use_p2d`（`true`）/`texture_out`（`"outColor"`）；`alphaIsLuminance` 与 p2d 连接仅对 `file` 生效。实施后移除本节。

### 颜色校正配置

- `config/colorCorrection/` 是单一来源：`common.json` 声明通用参数（`type`/`neutral`/`combine`；通用 Hue 周期固定 360°，无 `period` 字段）；其余文件按 Maya `node_type` 命名（必须 `<node_type>.json`，无版本字段、无旧单文件/双读兼容），包含 `renderer`/`plugin`/`default_target`/`input`/`output`/`target_modes`/`modes`（`when` 开关、`params` 含 `encoding`/`algorithm`/`range`/可选 `writable` 缺省 `true`；可选 `accepts`/`derived`/`target_only` 均为运行字段，不写证据元数据）。
- `params` 映射与 `derived` 输出不写 `type`（出现即按未知字段拒绝）；`core/config/cc_encoding.py` 编码类型表由 `schema.py` 与 `loader.py` 共用，区分原生 Maya 与通用参数类型，未登记编码报错不兜底；加载器将推导后的原生 `mapping.type` 交给 `validator.py` 核对 Maya 实际类型/枚举/硬范围；验证等级与实验依据仅写入文档。
- `ConfigLoader` 发布类型化配置（`CCParameterSpec`/`CCMode`/`CCParamMapping`/`ColorCorrectionConfig`）与双索引：`cc_by_node_type`（含非默认节点，供源识别、`node_utils.is_cc_node()`/`get_all_cc_types()`）和 `cc_target_by_renderer`（每渲染器唯一 `default_target`，供转换与 Builder 选目标）。禁止在 Python 中硬编码 CC 渲染器名、节点类型、属性名或维护 CC 类型列表。
- **Redshift `updated` 或 Arnold → V-Ray 均有意跳过非中性饱和度映射**。记录 WARN 和 `issues`，继续转换其他可表示参数。不要仅靠换算数值范围放开写入，也不添加补偿节点。Redshift `updated` → Arnold 仍支持 `S ∈ [0, 1]`。
  - **Redshift `updated` → V-Ray（渲染实测）**。Redshift 以 RGB 最大值为去饱和参考，V-Ray Standard 和 Advanced 均取最大值与最小值的中点。亮度差随像素变化，用固定偏移补偿会抬高灰阶。`Saturation=0.7`、`Level=2` 时，直接写 `S-1` 的色卡最大通道绝对误差约为 `0.1862`，已测单节点联合拟合方案中最低仍约为 `0.1535`，均超过[线性 RGB 验收阈值 0.05](docs/verification/COLOR_CORRECTION_zh.md#cc-results)。
  - **Arnold → V-Ray（算法推断与离线验证）**。Arnold 与 Redshift `updated` 的饱和度映射均声明为 `hsv_scale`，据此推断直接换算到 V-Ray 也会产生随像素变化的亮度偏差。离线规划已确认 `Saturation=0.7` 时，`standard` 报 `algorithm_mismatch`，`advanced_gain` 报 `unsupported_algorithm`，两者均跳过写入。此方向未做色卡对照渲染，不能引用上述 Redshift 误差作为 Arnold 实测值。

### 色彩空间

- `config/colorSpace.json`：`colorSpaces.{role}.aliases` OCIO 名称 + `commonAttributeRoles` 单源属性角色映射，只列通用属性名（渲染器属性名由 `config/material/*.json` 动态扩展；`default` 键已移除）；`config/texture_channels.json` 的文件名关键词按通道 `type` 分组为 srgb/raw，单一来源。
- 唯一 matcher 核心在 `core/colorspace/`：`matcher.py` 的 `ColorSpaceMatcher` = `NameDriver` + `ChannelDriver` + `ColorSpaceResolver`；`models.py` 与 `name_driver.py` 不依赖 Maya，可离线导入；`MatchResult` 携带 state/prematch/diagnostic/`evidence_complete`；`apply_matched()` 接收 `MatchResult`，不消费 UI 表格数据。
- `NameDriver` 文件名匹配走 `filename_match.py`；短别名按完整 token 参与匹配；命中通道后按 `texture_channels.json` 的 `type` 映射 role（`color`→`srgb`、其余→`raw`），同 role 去重、不同 role 保留 `AMBIGUOUS`；用去扩展名的 stem 归一化（`rock_col.jpg` → `rock_col`），避免末尾短别名被扩展名粘住。
- 通道匹配 BFS 追踪 file 全部下游连接并规范化属性名，保留 depth/budget 保护；`trace_channel_targets()` 返回 `TraceResult`（`targets`/`complete`/`truncated`/`depth_limited`/`errors`）。证据完整性：深度或预算截断时，仅有 channel 证据且不完整会将状态降级为 `AMBIGUOUS`（需人工确认），文件名证据完整仍可 `MATCHED`。`apply_matched(..., revalidate=True)` 写入前重新匹配，已变化行计入 `stale` 且不应用；`evidence_complete` 由诊断列消费，证据不完整时追加 `[channel evidence incomplete]`。
- 整套共有关键词：`scan()` 先按 file 所在目录分组统计关键词命中，被 ≥60%（目录 ≥3 个 file 节点）文件共有的关键词视为整套后缀、不作为单文件证据（`NameDriver.match(..., ignore_aliases=...)`）；过滤后若没有任何节点得到 filename 证据，则整场景重跑一次不过滤（兜底）。
- UI 入口为 Colorspace 标签页（`ui/tabs/colorspace_tab.py`，缓存扫描结果驱动展示/应用）；Node Tools 不提供 colorspace 操作。会话别名：Batch 面板自定义通道名经共享 `ConfigLoader` 生效，Colorspace 每次 `scan()` 前 `reload_name_driver()` 重建匹配器（无内置单字母表）。

## UI、操作状态与日志

### 界面与操作状态

- `ui/main_window.py`：QMainWindow + QTabWidget，6 个标签页：Converter / Material Builder / Batch Builder / Colorspace / Node Tools / Log；目标材质下拉框统一经 `ui/widgets.py:populate_material_targets()` 从 `ConfigLoader` 填充；`ui/styles.py` 为 QSS 暗色主题。
- `ui/feedback.py`：`qt_maya_logger(label)` 操作反馈装饰器（START / 成功横幅 + 错误弹窗）。所有反馈均 best-effort：logger / 弹窗 / 横幅任一环节失败都不得改变业务控制流——logger 失败回退 `_report_terminal`（stderr，不依赖 logger/UI/Maya），弹窗失败记录 WARN；原始异常始终重新抛出。core 禁止 import ui，反馈装饰器只能放 UI 层。`show_result_banner(failed, with_issues, ok_message=..., partial=...)` 严重级别顺序：failed > partial（仅部分 SG 接线）> with_issues > success。
- `ui/operation_state.py`：`OperationGuard`（Qt-free）：`try_begin()` 拒绝重入并置 busy，`end()` 在 finally 解锁；`main_window.py:_set_busy()` 据此禁用全部 6 个标签页注册的提交控件（`widgets.py:set_enabled()` 忽略已销毁控件），保证 `processEvents()` 期间跨页重复提交不会产生第二个批次。Maya 场景命令仍留在主线程，不因批量引入后台线程。

### 日志与错误处理

- `core/logger.py`：`Logger`，结构化级别（ERROR/WARN/SKIP/INFO/DEBUG/OK）+ 环形缓冲 + `scope()` 上下文；可选 `event`/`details` 与独立于 `drain()` 的同步 `add_sink()`/`remove_sink()`；UI 不注册回调，由 `ui/log_panel.py` 的嵌入式 `LogViewer` 在 Log 标签页可见时每 150ms 经单消费者 API `drain(after_seq)` 拉取（返回新记录 + 上次 drain 后被逐出的 `evicted_seqs`；落后超过一个完整缓冲区时返回 `reset=True` 全量快照）；标签页隐藏时暂停拉取，切回一次性补拉（必要时整体重同步）。
- `core/reporting/`：操作报告会话在内存保留本次全部记录（不受上述 20,000 条环形缓冲淘汰影响，内存随日志量增长）；刷新策略为非 DEBUG 立即刷新、DEBUG 距上次刷新至少 0.25 秒才刷新、结束时刷新收尾，无后台定时器或线程。最终化失败或强制中断只保证已刷新记录（未刷新 DEBUG 缓冲可能丢失）；结构化正文保留在内存，完整全文仅在记录采集完整时可用。导出报告与 Log Copy 文本做尽力而为的脱敏（路径、当前用户名、机器名），不修改实时日志记录。
- 所有 `except` 必须 `as exc` 并写入 logger（至少 WARN）；禁止 `except: pass`、静默 early return、静默 fallback。`scripts/check_no_silent_pass.py` 以 AST 结构检查强制：每个 `except` 块必须记录日志、`raise`、调用 `report_terminal`，或带显式 `# noqa: silent-fallback <原因>`（仅用于连 stderr 都不可用的场景，如 `report_terminal` 自身）；`print`/`cmds.warning` 同样按 AST 检测。
- core 业务代码禁止直接 `print()` 和 `cmds.warning()`，统一写入 `core.logger.get_logger()`；默认可见级别 ERROR/WARN/SKIP/INFO，属性级细节用 DEBUG（默认隐藏，用户可勾选）。
- Logger 与 UI `LogModel` 共用 `DEFAULT_MAX_RECORDS`（20,000），两侧必须有界；UI 通过 `evicted_seqs` 同步移除 Logger 已淘汰行，保持两侧一致。
- `Logger.scope(source=...)` 是词法作用域：显式 source 覆盖外层，空 source 继承外层，单条日志 `source=` 优先级最高；退出恢复。

- 需要右键选节点的日志，必须在写入时通过 `nodes=` 传入节点；UI 只读取 `record.nodes`，禁止解析 `message` 提取节点。`Logger` 只对节点清洗去重（忽略 `None`），不拆分 plug；plug 转节点名用 `core.scene.node_utils.node_name_from_plug()`。`nodes=` 快照上限为 `core.logger.MAX_NODES`（50），超出折叠为 `...(+N more)`，禁止把整个选择集原样写进环形缓冲。日志节点是一次性快照，不保证时效性；右键选择直接 `cmds.select`，不做存在性判断。
- 高频循环连接（如 p2d → file）循环内用 `BuilderContext.connect(..., quiet=True)` 静默逐条成功 DEBUG，循环后只发一条带 `nodes` 的汇总 DEBUG；`quiet` 只静默成功路径，失败仍写带 `nodes` 的 ERROR。
- 性能优先：日志只追加环形缓冲；批量转换/构建期间每 5 个材质（且必定包含最后一个）才 `processEvents()` 一次。反馈链防护见 `ui/feedback.py`。

## 渲染 CPU 线程上限（硬性规则）

- **同机渲染线程总上限为 20**。主代理和所有子代理启动任何渲染前（包括探测、标定、预览、批渲染和验收），必须显式限制渲染器的 CPU 工作线程。单任务设为 20；并发时由主代理统一分配各任务的正整数线程数，所有同时运行任务的分配之和不得超过 20。禁止自动使用全部核心。
- 仅在本次进程、子进程环境或隔离场景副本中设置，禁止修改用户偏好或原场景。启动前核对线程预算与设置，渲染后逐次核实实际线程数。**无法确认限制、缺少所需证据或发现超限时，暂停启动新渲染并向用户反馈。**
- 以下示例为单任务；并发时将 `20` 换成本任务分配值。Maya 2024 CPU 批渲染的线程参数放在 `-r` 指定的渲染器之后、场景路径之前。使用 `mayapy` 时，在渲染设置节点创建后、渲染前设置并回读相应属性。

### V-Ray 与 Arnold（Maya 2024）

- **V-Ray**：`Render.exe -r vray -threads 20 "scene.ma"`；隔离场景副本中使用 `cmds.setAttr("vraySettings.sys_max_threads", 20)`。`0` 表示自动，禁止使用。CLI 会移除该属性的渲染层覆盖，仅用于隔离副本。属性方式已实渲验证；CLI 已核对 `%ProgramFiles%\Chaos\V-Ray\Maya 2024 for x64\maya_vray\rendererDesc\vrayRenderer.xml:109`（搜索 `n="threads"`）。
- **Arnold**：`Render.exe -r arnold -ai:threads 20 "scene.ma"`；先执行 `cmds.setAttr("defaultArnoldRenderOptions.threads_autodetect", 0)`，再执行 `cmds.setAttr("defaultArnoldRenderOptions.threads", 20)`。参数定义见 `%ProgramFiles%\Autodesk\Maya2024\bin\rendererDesc\arnoldRenderer.xml:121`（搜索 `n="ai:threads"`）。同时使用 CLI 和场景属性时，已在 22 张 EXR 中核实 `arnold/threads=20`。
- 两者每次实渲后均须在 PowerShell 中检查输出 EXR 的对应线程字段，确认符合本任务分配值：

```powershell
oiiotool.exe --info -v "frame.exr" | Select-String 'vrayInfo/threads|arnold/threads'
```

### Redshift 2027.1.0

启动渲染子进程前，在传给该子进程的环境中设置 `env["REDSHIFT_CPUAFFINITY"] = "20"`。逐次检查日志 `Various systems will use up to 20 threads` 中的数值。已有 24 次 CUDA 渲染确认此 CPU 辅助线程限制；纯 CPU 后端未验证，不能据此认定其线程限制生效。

### RenderMan for Maya 28.0（Maya 2027，Render.exe 批渲染）

批渲染路径不会转发 `rfmRenderThreads` 偏好。参考独立项目 `light-intensity-lab` 的 `light_lab/adapters/renderman.py`（`thread_hook_mel`）和 `light_lab/renderman_runtime.py`（`install_thread_limit`、`parse_thread_evidence`），在本项目独立实现。禁止运行时导入该项目或修改 `sys.path`。

1. 在隔离场景副本中，将调用 Python 安装函数的 MEL 写入 `defaultRenderGlobals` 上所有存在的 `preRenderMel`、`preMel` 属性，逐项回读。两者均不存在或任一回读不符时停止。
2. 安装函数仅在隔离渲染进程内包装 `rfm2.render.rman_cmd`，重复执行时避免嵌套包装。对 `render` 命令追加 `-numThreads 20`（并发时用分配值）。如已有 `-numThreads` 或 `-t`，逐项核对其值；一致则不重复追加，冲突或无法确认时停止。
3. 每次渲染日志中必须至少有一条 `Rendering with ... N render threads` 记录，且**所有**记录的 `N` 都不得超过本任务分配值。仅回读 MEL、确认钩子安装或看到命令参数均不足以证明实际线程数。缺少记录或超限时暂停后续渲染并反馈。

## 测试与开发工作流

- **两半布局**：纯 Python 套件（`tests/*.py`，`tests/conftest.py` 将 `maya.cmds` 打成 dummy stub）由 CI 运行；Maya 集成套件 `tests/mayapy/`（真实节点/连接/插件）本地经 `tests/support.py`（`maya.standalone` 初始化、每例新场景、按可用插件加载渲染器）用 `mayapy -m unittest discover -s tests/mayapy -t tests -v` 运行，不进 CI。`pytest.ini` 的 `addopts = --ignore=tests/mayapy` 保证纯 pytest 只收集前者；详见 `docs/development/TESTING_zh.md`。
- CI 为 Ubuntu + Python 3.11 + PySide6（不做多平台矩阵），依赖走 `requirements-dev.txt`（运行时零依赖）；mayapy 套件启动打印 `support.describe_environment()`（Maya/Python/OCIO/插件）；`tests/mayapy/test_perf_baseline.py` 记录 `cmds` 调用次数与耗时作为性能基线。
- 开发步骤：
  1. 编辑代码后通过 Shelf 重新运行根目录 `main.py`；模块缓存问题持续时关闭窗口后重跑。
  2. 纯 Python 测试：`python -m pytest tests/ -v`。
  3. Maya 集成测试：`mayapy -m unittest discover -s tests/mayapy -t tests -v`。
  4. 提交后 GitHub Actions（`.github/workflows/test.yml`）在 `main` push 和 PR 上自动跑 `pytest`、守卫脚本与发行源码校验；本地验证命令与 CI 一致。
  5. 本地实景复验：
     - 只读使用本地实景场景（客户端资产，路径/文件名/节点名不写入仓库）。
     - 合成参考脚本仅本地归档（Git 忽略，不写入正式文档）；Arnold 合成参考场景断开默认 `defaultArnoldRenderOptions.imagers` 连接，要求新建空 `--out-dir`。
     - 一次性诊断脚本保留在 Git 忽略的临时工作目录，必须显式 `--scene`/`--out-dir`，verify 另需 `--repo` 或从仓库工作目录运行，保存临时渲染场景时需显式 `--camera`。
     - 所有报告、日志、EXR、PNG 预览只写入新建唯一临时目录；不保存原场景/引用，不改项目磁盘资产。结果见 `docs/verification/COLOR_CORRECTION_zh.md#cc-live-verification`。

## 常见陷阱

| 症状 | 根因 |
|---|---|
| 转换没有任何反应 | JSON `node_type` 与 Maya 实际节点类型名不匹配 |
| 新节点在 Hypershade 不可见 | 用了 `cmds.createNode` 而非 `cmds.shadingNode` |
| CC 节点检测不到 | 只检查了直连 — 用 `listHistory` 搜索任意深度上游（含经过中间节点与串联 CC） |
| 凹凸和法线混淆 | 共享类型节点（`bump2d` / `RedshiftBumpMap`）需检查 `inputType`/`bumpInterp`；法线空间靠 `normal_space` 传递 |
| V-Ray 凹凸类型属性设置失败 | 属性名是 `bumpMapType`，不是 `bumpType` |
| `outAlpha` → `input` 连接失败 | float → color 不兼容，用 `smart_connect` 回退 `outColor` |
| float3 值设置到 float 属性报错 | 源颜色(float3) 目标标量(float) — 自动回退取第一个通道 |
| float 值设置到 float3 属性报错 | 目标颜色(float3) 源标量(float) — 自动广播 `(v,v,v)` |
| 转换后共享 CC 的源材质、未选中材质或中间节点被改写 | 跨渲染器原地替换会重定向源 CC 的全部下游信号插槽并断开旧链接；中间节点与旧 CC 保留，不复制节点、不插入补偿节点。操作改写原网络，先保存场景；同渲染器复用原链不改写 |
| CC 未验证/近似映射被写入目标 | 未标 `writable: false` 或缺 `accepts` 守卫；仅已确认映射可写（Redshift default 仅 Level、updated 额外受保护 S∈[0,1] 与实测 Gamma/Level 组合、Maya 全部检测专用、V-Ray advanced_gain 的 gain/offset 与受保护 Gamma 组合）；源侧非中性值报告不传播；S>1、负参数、非中性对比度、未验证模式/组合记 WARN 并保留可表示参数 |
| CC 模式切换/节点创建/关键接线失败后 SG 仍改接 | 目标模式配置/切换/验证、节点创建、CC 输入或关键接线失败为 critical 并中止材质提交；该材质已改写的 CC 边会回滚，回滚失败记入 `rollback_failures` 与 `reason`；普通参数写入/回读失败仅 WARN `issues` 并保留可用接线；派生参数组恢复无法确认为 critical `recovery_failed` |
| 新增渲染器报 `unknown renderer` 或 `native renderer group` | `renderer` 未在 `config/renderers.json` 注册、拼写错误，或把 `native` 分组（如 `maya`）用作 `material.renderer`；注册表损坏时先修复其结构错误 |
| Alpha Is Luminance 未按预期开启或跳过 | 检查目标渲染器在 `config/renderers.json` 的 `alpha_is_luminance`（缺省 `true`；现有 Redshift 配置为 `false`），不是代码分支 |
| 转换失败后场景一半新一半旧 | 提交已事务化：SG 接线快照不可读时改接前中止（`reason` + `sg_failures`，计入 `unwired`，场景零改动）；快照完整时任一 SG 接线失败只回滚实际改写过的 SG（`restored`/`sg_failures`/`wired_before_rollback`；锁定插槽无法恢复记 ERROR） |
| 批处理中重复点击产生两次构建 | `OperationGuard` 拒绝重入并禁用提交控件；Maya 场景命令仍在主线程 |
| Redshift hue=0 转 Arnold 得到 -1 | 各渲染器 hue 周期/中性点语义不同 — 新 CC 配置以 `hue_degrees` 的 `period`/`center` 声明（Arnold `period=1, center=0`，其余 `period=360`，Maya `center=0`；旧 `hue_range`/`hue_center` 已移除） |
| 材质转换后消失 | ShadingEngine 未重新绑定；检查 SG 替换逻辑 |
