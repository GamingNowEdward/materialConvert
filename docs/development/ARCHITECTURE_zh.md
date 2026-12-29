# 架构

[English](ARCHITECTURE.md) | **简体中文**

[返回首页](../README_zh.md)

相关文档：

- 测试指南：[简体中文](TESTING_zh.md) · [English](TESTING.md)
- 配置参考：[简体中文](../reference/CONFIGURATION_zh.md) · [English](../reference/CONFIGURATION.md)
- 转换参考：[简体中文](../reference/CONVERSION_zh.md) · [English](../reference/CONVERSION.md)
- 颜色校正参考：[简体中文](../reference/COLOR_CORRECTION_zh.md) · [English](../reference/COLOR_CORRECTION.md)
- 材质验证：[简体中文](../verification/MATERIALS_zh.md) · [English](../verification/MATERIALS.md)
- 颜色校正验证：[简体中文](../verification/COLOR_CORRECTION_zh.md) · [English](../verification/COLOR_CORRECTION.md)

## 范围与发行包边界

工具在 Maya 内运行，使用 Maya 自带的 Python、PySide 与 `maya.cmds`，运行时零外部依赖。用户发行包包含 `install.py`、`main.py`、`material_convert/`、`config/`、`icons/`、`docs/`、`VERSION`、`README.md` 和 `LICENSE`。`scripts/`、`tests/`、`.github/` 及本地工具等开发验证资产只存在于源码仓库，不会随发行包分发。

核心没有针对单个渲染器的分支或专属模块。所有渲染器均由同一组配置族描述，并经过同一套转换、构建、校验和颜色校正管线。渲染器身份与渲染器级策略来自 `config/renderers.json`；节点级映射来自 `config/material/`、`config/bumpNormal.json` 和 `config/colorCorrection/`。

## 启动与隔离加载

`main.py` 通过项目专属标记文件（`material_convert/__init__.py`、`material_convert/ui/main_window.py`、`material_convert/core/config/__init__.py`、`config/renderers.json` 和 `config/material/common.json`）解析项目根目录。它先检查 `__file__`，再检查 `sys.path` 上已有条目，以兼容没有 `__file__` 或残留旧 `__file__` 的旧版执行环境；不含标记文件的目录会被拒绝。

- 包通过 `importlib.util.spec_from_file_location` 从绝对路径加载；永不修改或重排 `sys.path`。
- 仅同名、或位于非本项目目录的外来 `material_convert` 模块会被检测并保持不动。重载前只移除物理上属于本项目包副本的模块。
- 重载先关闭旧窗口。旧窗口正在执行操作时 `close_previous` 会拒绝重载，避免进行中的操作在模块卸载后中断。
- 活动窗口以稳定对象名存放在 `QApplication` 实例上，因此能跨包重载保留，不会因模块全局变量被替换而丢失。
- `main.py` 暴露 `show()`，仅在 `run_name="__main__"` 下打开窗口。
- 找不到合法项目根目录时，由于项目 logger 尚不可用，启动器把错误写入 stderr。

`material_convert.core.__init__` 是延迟加载的公共门面，只暴露五个入口：`ConfigLoader`、`MaterialConverter`、`node_utils`、`apply_prerequisites` 和 `apply_attr_prerequisites`。延迟加载让纯 Python 模块无需导入 `maya.cmds` 即可使用。所有 UI 模块通过 `material_convert/ui/__init__.py` 获取 Qt、shiboken 和 Maya 模块；该文件先探测 PySide2，再回退 PySide6，并可选探测 shiboken2/shiboken6。

## 核心域与依赖规则

`material_convert.core` 分为七个域加根 `logger`。core 内部一律使用相对导入，不保留旧扁平模块或转发 shim。

| 域 | 职责 | 允许依赖的 core 域 |
|---|---|---|
| `config` | JSON 加载与类型化配置、渲染器注册表、离线结构校验、CC 编码类型表、运行期配置校验 | 无（可用 `logger`） |
| `scene` | Maya 节点工具、前置条件、配置驱动的金属度近似、只读贴图统计 | `config` |
| `texture` | 共用的文件名/通道匹配、目录扫描器、可编辑扫描模型、候选项与构建计划 | `config` |
| `conversion` | 材质转换调度、属性、凹凸/法线、CC、置换、共用规则、结果模型及纯 CC 编解码/映射/参数逻辑 | `config`、`scene` |
| `builder` | Material Builder、Batch Builder、共享构建上下文、构建结果模型 | `config`、`scene` |
| `colorspace` | Name Driver（纯 Python）、下游通道 BFS Driver、色彩空间解析器、匹配调度器 | `config`、`scene`、`texture` |
| `reporting` | 操作报告会话、结构化事件消费、Markdown 格式化、隐私脱敏与历史文件持久化 | `conversion`、`builder`（仅结果模型） |
| 根 `logger` | 结构化有界进程内日志 | 无 |

附加依赖规则：

- 任意域都可使用根 `logger`。
- core 永不导入 UI 层（`material_convert.ui`），不使用 `core`、`ui`、`main`、`material_convert` 等顶层或绝对内部导入，也不解析到 `material_convert.core` 之外的动态/相对导入。
- 纯模块（`colorspace/models.py`、`colorspace/name_driver.py`、`config/schema.py`、`config/renderer_registry.py`、`config/cc_encoding.py`、`conversion/results.py`、`conversion/cc_mapping.py`、`conversion/cc_parameters.py`、`conversion/cc_algorithms.py`、`conversion/rules.py`、`builder/results.py`、`reporting/*`）不依赖 Maya 或 Qt。离线测试会在阻止导入 `maya` 和 PySide 的干净子进程中验证这一点，并验证根 `config/` 能按包位置解析。
- `tests/test_core_architecture.py` 以 AST 检查守护这些边界。改变依赖方向必须同步修改架构测试，并作为有意的设计决策。

## 配置与校验

### 渲染器注册表

`config/renderers.json` 是合法渲染器 ID 与渲染器级策略的单一来源。每个条目可声明：

- `short_name`：生成名称时使用的节点命名缩写，缺省回退渲染器 ID。
- `alpha_is_luminance`：目标渲染器是否执行 Alpha Is Luminance 修正，缺省 `true`。
- `native`：标记 Maya 原生分组，可无材质配置，不能作为 `material.renderer`。
- `surface_slot` / `displacement_slot`：着色引擎插槽，缺省 `surfaceShader` / `displacementShader`；场景 SG 缺少自定义插槽时回退标准插槽。
- `native_patterns`：对其他渲染器而言视为外来节点类型的兼容性模式。

`core/config/renderer_registry.py` 定义允许字段、默认值、重复键检测和原子注册表校验，由离线 schema 与 `ConfigLoader` 共用。注册表错误记录为 ERROR，并阻止发布材质、bump/normal 与 CC 配置，非渲染器配置仍会加载。

### 材质、凹凸/法线与颜色校正配置

- `config/material/common.json` 定义通用 PBR 属性分组和关联颜色与权重属性的 `color_weight_pairs`。
- `config/material/<NodeType>.json` 包含 `material` 元数据（`node_type`、`uiPanel_display_name`、`renderer`、可选 `plugin`、`short_name`、`output`、`prerequisites`、`builder_prerequisites`、`invert`、`fold_weight`、`emission_scale`、`limitations`、`metallic_model`），以及映射段和可选 `displacement` 段。未知或原生渲染器、非法转换规则都会拒绝该材质条目。
- `config/bumpNormal.json` 按渲染器定义凹凸和法线映射并支持 `common` 默认值。映射可声明模式开关值、`normal_space` 开关值和 `normal.extra_nodes`（继承 `file_source`）。每个声明的字段都在转换或构建代码中有消费方。
- `config/colorCorrection/common.json` 定义通用 CC 参数。其余文件按 Maya `node_type` 命名，声明渲染器、插件、`default_target`、输入/输出属性、可选 `output_roles` 与 `input_mask`、`target_modes` 及模式（开关条件、参数映射、编码、算法、范围、`writable`、`accepts`、`derived`、`target_only`）。`ConfigLoader` 发布类型化配置及两个索引：`cc_by_node_type`（用于所有已配置 CC 节点类型的源识别）和 `cc_target_by_renderer`（用于转换与构建的每渲染器唯一默认目标）。
- `config/builder_naming.json` 声明生成节点前缀/后缀、layeredTexture 默认值与完整链 ramp 停靠点。`config/colorSpace.json` 定义角色别名与通用源属性关键词。`config/texture_channels.json` 定义按通道类型分组的文件名别名、优先级、通用属性、忽略关键词与扩展名。

### 加载、校验与会话覆盖

`ConfigLoader` 先加载注册表，再加载 `material/common.json`、按文件名排序的材质、`bumpNormal.json`、颜色校正、构建命名、色彩空间及贴图通道配置。失败按目录/注册表原子拒绝，不发布半成品。重复 `node_type` 保留排序最前的文件并记录 ERROR。

`core/config/schema.py` 中的离线结构校验检查 JSON 结构、必需/未知字段、类型、重复节点类型、跨引用、转换规则、`normal_space` 值、CC 参数/模式/编码/算法组合、范围、`writable`、唯一默认目标和构建命名数组长度；返回带文件名与字段路径的 `ConfigIssue`，不依赖 Maya。

`core/config/validator.py` 中的运行期校验先执行离线检查，再创建临时 Maya 节点核对节点类型、映射属性、前置条件、invert、`emission_scale`（通过节点类型属性查询核对存在与数值/布尔类型）、置换以及 CC 属性/值/枚举/范围，结束后清理临时节点。插件通过 `pluginInfo` 查询并尽可能自动加载；插件不可用时整组标记 SKIP 并跳过，绝不产生 ERROR/WARN。SKIP 计数单独统计，不计入失败。

Batch Builder 界面中的会话级通道名覆盖经 `set_session_overrides` 保存到共享 `ConfigLoader`，永不写盘。扫描器会用覆盖重建；Colorspace 匹配器也从同一 loader 重建 Name Driver。

## 转换数据流

总体转换流程：

```
源材质属性
  -> 源材质 JSON（渲染器、属性映射、规则）
  -> 通用属性值与已分类网络
  -> 目标材质 JSON（渲染器、属性映射、规则）
  -> 目标材质网络
  -> 事务化着色引擎提交
```

`MaterialConverter.convert()` 执行以下阶段：

1. 识别源 Maya 节点类型，解析源/目标 `MaterialConfig` 与渲染器 ID。识别或配置失败时返回带 `reason` 的失败 `ConversionResult`。
2. 收集已映射的通用源属性，把黑色颜色值自动归零并报告已配置的通道限制。按 `material.invert` 声明解析需要反转的通用属性。
3. 在创建任何目标节点之前，先枚举接入源材质已配置输出属性的全部着色引擎。查询失败则中止转换；浮动材质 SG 数为 0，不算失败。目标材质前置条件失败则中止。
4. 用 `cmds.shadingNode(..., asShader=True)` 创建按源材质名与 `material.short_name` 命名的目标材质并标记已创建，应用已配置前置条件，然后转换子网络：
   - 凹凸/法线转换识别独立节点、共享类型节点及内嵌节点；不受支持的法线空间等仅作为 issue 上报；关键失败在 SG 提交前中止。
   - 跨渲染器 CC 链被收集并原地替换；同渲染器转换复用现有链。
   - 跨渲染器置换在改动任何 SG 之前完成准备。
   - 属性传递复制通用值，处理颜色-权重对、折叠权重与 `emission_scale` 除数倍率（每批次共享按需设置快照，独立转换重新读取，结束或异常清理），向量/标量广播规则，转移贴图/CC 链；除 Glossiness 连接使用 `reverse` 外，Converter 不创建换算、折叠或补偿节点：常量直接计算，动态连接保留可用上游并逐材质记录 WARN issue，既有上游节点原样保留；目标材质声明 `metallic_model` 时调用配置驱动的金属度模型。
5. CC 转换把颜色校正图当作每个材质独立的事务。源 CC 节点通过 `listHistory` 在任意上游深度识别。纯 Python 映射解码源模式与参数、选择目标模式，并写入/回读目标开关和参数。跨渲染器替换会转移上游输入或常量 RGB（回读验证），把源 CC 的全部下游信号插槽（源材质、未选中的共享消费方、中间节点以及 alpha/分量等精确输出）重定向到目标 CC，断开被替换的旧链接并保留旧节点。目标缺少所需输出角色时以 `output_role_missing` 关键失败；目标渲染器没有 CC 配置时，直连且带上游输入的 CC 尽可能旁路，间接链报告为不支持。参数写入/回读问题通常仅记 WARN issue，但派生参数组恢复无法确认时属于关键失败（`recovery_failed`）。同一批次内成功的源 CC 会复用；失败的材质会回滚其已改写的 CC 边并上报回滚失败。
6. 金属度模型近似只使用已有场景节点，并在配置允许时读取静态 PNG 统计：可设置常量或映射已验证的单通道灰度贴图，绝不创建辅助或补偿节点，绝不修改源 `file` 节点或共享贴图设置，每次近似或被拒绝的反向推断都记录 WARN issue。贴图统计只接受路径为绝对路径、尺寸受限、格式受支持的简单静态 PNG，只读取所需摘要数值。
7. 把着色引擎接线作为事务提交：
   - 从渲染器注册表解析每个 SG 的源/目标 surface 与 displacement 插槽；自定义插槽不存在时回退标准插槽。
   - 先快照所有相关插槽的上游连接。任一快照读取失败则在改接前中止（`reason = "failed to snapshot shading engine wiring"`、`sg_failures`、`wired = 0`，已创建目标材质计入 unwired）。
   - 拒绝覆盖连接了无关节点的目标插槽，并在改接前中止。
   - 先改接 surface 连接，再应用已准备的置换计划。任一步失败只恢复本次提交实际改写过的插槽，记录 `restored`、`sg_failures` 与 `wired_before_rollback`，设 `wired = 0`、`converted = False`。
   - 成功时设 `converted = True`、`wired = total_sgs`（浮动材质为 0）。在“全有或全无”策略下，`partially_wired` 是保留的模型状态，原子提交不会产生部分接线成功。
8. 提交成功后才按目标渲染器的 Alpha Is Luminance 策略处理已映射目标属性：避开 opacity、递归追踪上游 file 节点，并跳过金属度模型源的跨渲染器导出以保护共享源贴图。失败仅作为 WARN issue。
9. 返回 `ConversionResult`。`summarize_results()` 分类 skipped、failed、unwired、converted、partial_wired 与 with_issues；unwired 在一般失败之前判断，因此已创建但未接到任何 SG 的材质计为失败，绝不视为普通成功。

批量转换（`convert_all`）把所有材质包在单个 Maya undo chunk 中，逐材质隔离失败以免一个失败中止整批，共享批次级缓存，并在每个材质后在调用线程调用 `on_progress(done, total, result)`；进度回调异常只记 WARN 并忽略。已跳过材质（已是目标类型或无法识别）返回 skipped 的 `ConversionResult`。

### Maya 节点铁律

- 所有场景操作只使用 `maya.cmds` 与 `"node.attr"` 插槽；不使用 pymel。
- 着色器与工具节点用 `cmds.shadingNode(asShader=True)` / `asUtility=True`（纹理用对应纹理类型）创建，确保 Hypershade 注册；最终节点绝不用 `cmds.createNode`。
- 转换后旧材质、凹凸/CC/置换节点永不删除，只从着色引擎断开并保留在场景中。
- 属性传递循环跳过 `normal_bump`、`displacementScale`、`displacementTexture`，由专门模块处理。
- 置换配置 `node_type: "displacementShader"` 是哨兵值：直接把纹理连接到 SG 置换插槽，而不是创建节点；其他置换节点类型才创建真实节点。
- JSON `node_type` 必须与 Maya 区分大小写的节点类型完全一致。

## 构建与批处理数据流

`MaterialBuilder.build()` 把单个材质构建包在一个 undo chunk 中并调用 `_build()`。输入是映射到通用通道名的贴图路径以及 `channel_options`。normal/bump 模式由通道选项推导（缺省 normal）；`displacementTexture` 是否存在决定是否构建置换。

- `BuilderContext` 负责从 `builder_naming.json` 查询命名、通过带 `asShader`/`asTexture`/`asUtility` 的 `shadingNode` 创建节点、连接辅助、layeredTexture 构建与路径清理。
- 材质元数据会在需要时加载已配置插件，创建材质节点和 `<material>SG`，解析渲染器 surface/displacement 插槽并把配置的材质输出属性（缺省 `outColor`）连到 SG surface 插槽。材质级前置条件必须成功，否则中止构建；逐通道 `builder_prerequisites` 在对应通道上应用，失败记录为 issue。
- 通道策略通用且由配置驱动：
  - 颜色通道使用参数化颜色链构建并参考 `color_weight_pairs`；可选完整链添加颜色校正、layeredTexture 与配置的 ramp 停靠点。ramp 停靠点缺失/非法或写入失败记为构建 issue。
  - 标量通道使用标量链构建器。`use_full_chain` 仅作用于 `specularRoughness`；metallic 与 opacity 始终直连。
  - 配置了 `metallic_model` 时通过共享金属度模型构建，不创建补偿节点，并把近似结果记为 issue。
  - 法线/凹凸节点来自 `bumpNormal.json`，包括已配置的 `extra_nodes` file 物化。置换来自材质 `displacement` 配置，包括哨兵直连和真实置换节点。
  - 可选快速选择集与颜色权重折叠遵循配置和调用参数。
- 每次构建开始时清空 `last_build_issues`，避免上一次材质的问题泄漏到下一次。

`BatchBuilder.build_material()` 把扫描器材质字典转换为通用 `input_paths` 与 `channel_options` 并委托 `MaterialBuilder`。`BatchBuilder.build_all()` 运行在贴图统计作用域和单个 undo chunk 中（与逐材质构建 chunk 嵌套合并），把逐材质异常捕获为 `BuildResult`、隔离失败、保护进度回调，并返回结果列表与汇总。

贴图扫描与可编辑批处理状态：

- `TextureScanner` 读取 `texture_channels.json`，应用会话别名与忽略项，把按最长优先排序的别名编译到共享 `ChannelMatcher`，并解析通道标记、优先级、位深/分辨率 token、忽略关键词、重复通道冲突以及目录中共有别名 token（目录内出现于至少 60% 文件且文件数至少为 3 的别名视为整套后缀；若过滤后无任何文件可解析，则回退不过滤解析）。
- 递归扫描按目录独立执行共有 token 判定，再合并结果。
- `TextureScanModel` 在不可变 `TextureScanResult` 之上叠加手工决定（忽略/恢复、候选选择、通道指派、材质重命名、撤销编辑）。它保留稳定候选/分组 ID，只使受影响分组的状态缓存失效，并生成冻结的 `BuildPlan`，包含采用的推荐项、缺失文件跳过、空组跳过、冲突跳过与混合分辨率问题。编辑不重新扫描目录；更改扫描选项或目录必须重新扫描，并仅在确认后丢弃编辑。
- 文件名匹配位于 `core/texture/filename_match.py`，由扫描器与 Colorspace Name Driver 共用。

## 色彩空间数据流

`core/colorspace/matcher.py` 定义 `ColorSpaceMatcher`，由以下组件构成：

- `NameDriver`：纯 Python 文件名匹配，使用共享 `ChannelMatcher` 与 `texture_channels.json`；命中通道的 `type` 映射为内部角色（`color -> srgb`，其他类型 -> raw），相同角色去重、不同角色保留歧义。匹配去除扩展名的 stem。
- `ChannelDriver`：对 `file` 节点下游连接执行广度优先追踪，深度限制为 4、节点预算为 1000，跳过记账容器与纹理源类型；把规范化后的目标属性名与 `colorSpace.json` 角色以及 `config/material/*.json` 属性名扩展关键词匹配。`TraceResult` 携带 `complete`、`truncated`、`depth_limited` 和 `errors`。
- `ColorSpaceResolver`：把内部角色解析为 Maya 可用输入色彩空间中第一个存在的配置别名；绝不静默回退到其他空间。

`scan()` 从共享 loader 重建 Name Driver、重置每次刷新的缓存、跨同目录兄弟 file 节点计算整套共有词，并只读评估每个 `file` 节点。最终状态为 `MATCHED`、`CONFLICT`、`AMBIGUOUS`、`UNMATCHED`、`INVALID`。来自不完整追踪且仅有通道证据时会降级为 `AMBIGUOUS`；完整的文件名证据仍可得到 `MATCHED`。`apply_matched(..., revalidate=True)` 在写入前对实时场景重新评估候选，已变化建议计入 `stale` 且不应用。只有 `MATCHED` 结果会被自动应用，并包含在单个 undo chunk 中。手动色彩空间指派使用 Maya 实际输入空间；忽略规则辅助会为所有 `file` 节点设置 `ignoreColorSpaceFileRules`。

## 缓存与状态生命周期

节点改名、删除或重连会让旧场景查询失效，因此独立操作之间不保留过期的场景查询。所有缓存都有明确生命周期：

| 所有者 | 缓存内容 | 生命周期与失效条件 |
|---|---|---|
| `ConfigLoader` | 已解析材质/凹凸/CC/色彩空间/贴图配置、注册表与会话级覆盖 | 会话对象；主窗口创建一次并注入构建器与标签页；覆盖只存在内存中 |
| `BumpConverter` | 批次级 `file` 节点索引（`_file_index`） | 在 `convert_all` 开始/结束和独立 `convert` 开始时重置；批次中新 file 节点会追加；不跨操作共享；嵌套转换会记录索引可能过期的 WARN |
| `CCConverter` | 批次源转换缓存（`_converted`、`_generated_targets`）与逐材质源条目/已报告问题/事务 | 一次 `convert_all` 内共享；`begin_material()` 清空逐材质状态但保留批次源缓存；`reset()`/`end_batch()` 清空全部；失败目标不进入缓存；事务回滚恢复该材质已改写的 CC 边 |
| `scene.texture_stats` | 以 `(path, srgb)` 为键的 ContextVar 数值均值与通道数 | 由 `texture_stats_scope` 包裹一次 `convert_all` 或 `build_all`；只存数字，不存 Maya 插槽或像素缓冲；超过 64 MiB、解码后超过 4096x4096 或不支持的 PNG 会被拒绝且不缓存 |
| `TextureScanModel` | 逐分组 `GroupState` 缓存、叠加决定与撤销栈 | 一次扫描会话；编辑只使受影响分组失效；重新扫描创建新模型 |
| `TextureScanner` / `ChannelMatcher` | 按最长优先排序的已编译别名表 | 每个扫描器实例；扫描时按当前配置/会话覆盖重建 |
| `filename_match` | 纯函数 `lru_cache`，缓存规范化 stem 与下划线正则模式 | 进程生命周期；输入是纯字符串与配置别名，不含 Maya 状态 |
| `ColorSpaceMatcher` / `ChannelDriver` / `ColorSpaceResolver` | 材质节点查询缓存、shader 类型缓存和可用 OCIO 色彩空间集合 | 每次扫描/重新验证时 `reset()` 清空；扫描前从共享 loader 重建 Name Driver；重建 Name Driver 不丢弃解析器的 OCIO 缓存 |
| `ConfigValidator` | 插件加载状态 `_plugin_cache` | 单次 `validate_all()` 运行；开始时重置 |
| `Logger` | 有界结构化记录环形缓冲、可选事件标识/详情与同步 sink 订阅 | 进程级单例；有界并单独追踪淘汰；不是场景缓存 |
| `OperationSession` | 当前操作的原始日志列表、结构化事件/诊断/网络汇总、增量报告文件句柄与完成快照 | 一次显式操作；嵌套开始共用会话，结束或异常时收尾并释放；不跨操作保留 |

禁止跨操作长期缓存 Maya 节点、连接或图拓扑。

## UI 架构

`MainWindow` 创建一个 `ConfigLoader`、一个 `BuilderContext` 和六个各自带 `OperationGuard` 的标签页。它注入共享 loader/context，从配置填充目标材质下拉框，应用暗色 QSS，使用 `__version__` 设置窗口标题，并跟踪当前 Log 标签页。

| 标签页 | 主要职责 |
|---|---|
| Converter | 刷新可转换材质、选择配置驱动的目标、用 `OperationGuard` 执行批量转换、每 5 个材质及最后一项时更新进度、显示汇总横幅 |
| Material Builder | 手工输入支持通道的贴图路径、配置驱动目标列表、完整链开关、快速选择集开关，经 `MaterialBuilder` 构建并报告问题 |
| Batch Builder | 目录扫描选项、Include Subfolders、Separate by Directory、Group Resolution Variants、独立位深 token、仅会话生效的 Custom Channel Names 编辑器、可编辑表格/操作/撤销编辑、跳过冲突选项、经 `BatchBuilder` 执行 Build Selected / Build All |
| Colorspace | 只读 Refresh 表格与诊断、带重新验证的 Apply Selected / Apply All Matched、手动色彩空间指派、行选择同步、忽略规则辅助 |
| Node Tools | 配置驱动的节点类型选择、着色引擎重命名、从 `place2dTexture` 创建 `file` 并复制属性与 UV/Filter 连接 |
| Log | Config Validation 控件、嵌入式全局 `LogViewer`、Open Log Folder 与仅清空实时日志的 Clear Log；Config Validation 同样记录操作报告 |

操作状态与安全：

- `OperationGuard`（无 Qt 依赖）实现 `try_begin()` / `end()`；拒绝重入时记录 WARN 并返回 False。`end()` 在 `finally` 路径调用并通知主窗口。
- `MainWindow._set_busy` 在任一操作运行期间禁用全部六个标签页注册的提交控件，防止 `processEvents()` 重绘期间从其他标签页发起第二个提交。解锁时调用各标签页的 `restore_action_states()`（例如 Converter 按最近一次报告快照恢复 Copy Report 按钮状态）。所有 Maya 场景命令仍在主线程执行，批量处理不引入后台场景线程。
- `ui/operation_report.py` 只做 UI 适配：在守卫接受提交后查询场景文件名/Maya 版本，创建 `OperationSession`，并在成功、失败或异常结束时收尾；场景查询/报告/剪贴板失败均不得改变业务结果或掩盖原始异常。Converter 在 **Convert All Materials** 旁提供分体 Copy Report 按钮（主按钮及菜单 Copy Report / Copy Full Report / Open Report / Open Log Folder），快照保存在标签页内存中，与磁盘文件或实时日志清空相互独立；快照只保存正文与完整文本边界，不需要解析标题；正文始终可复制，完整全文仅在采集完整时可用，否则对应操作禁用并提示。Log 标签页的 Open Log Folder 打开当前场景日志目录，Clear Log 只清空共享实时缓冲与表格。
- UI 批量进度回调只在每 5 个材质及最后一项时调用 `processEvents()`，兼顾响应性与开销。
- `ui/feedback.py` 提供 best-effort 操作反馈：START/成功横幅、警告横幅、错误弹窗和 `show_result_banner`。严重级别顺序为 failed > partial（仅部分 SG 接线）> with_issues > success。logger 失败回退到不依赖 logger 的 stderr 通道 `report_terminal`；弹窗/横幅失败会记录日志且不改变业务控制流；原始异常始终重新抛出。
- core 永不导入 UI；反馈装饰器只存在于 UI 层。

## 日志与错误处理

`core/logger.py` 实现与 UI 无关的 `Logger` 单例：

- 结构化级别：`ERROR`、`WARN`、`SKIP`、`INFO`、`DEBUG`、`OK`。
- `LogRecord` 携带单调递增 `seq`、时间戳、级别、来源、上下文、消息、规范化 `nodes` 快照，以及可选 `event` 事件标识和 `details` 详情字典；`Logger.add_sink()` / `remove_sink()` 提供同步观察者，独立于 `drain()` 消费游标和有界环形缓冲，sink 异常不会影响日志调用方。转换、构建、色彩空间与校验器在关键日志上附带结构化事件（保留材质、通道、原因码、参数值、插槽与节点），报告会话在记录产生时同步汇总诊断、网络操作和业务结果，不解析消息文本。`Logger.scope(source=..., **context)` 是词法作用域：显式 source 覆盖外层，空 source 继承，单条日志 `source=` 覆盖两者；context 合并；退出时恢复。
- `core/reporting/` 包含纯 Python 报告域：`session.py` 在显式操作被守卫接受后开始记录，向 `logs/<场景茎>/YYYY-MM-DD_HH-MM-SS_<操作>[_<渲染器>].md` 独占创建文件并按时间增量写入全部级别原始日志。非 DEBUG 记录写入后立即刷新；DEBUG 记录写入时仅在距上次刷新至少 0.25 秒时刷新；结束时刷新并关闭原文件，再把正文与 `Detailed Log` 写入同目录临时文件并原子替换；没有后台定时器或线程。嵌套开始共用同一会话，重试独立。最终化失败或强制中断保留已经刷新的记录（尚未刷新的 DEBUG 缓冲可能丢失）；被正常收尾的异常会记为错误并完成报告。写入失败只告警一次、不改存其他目录；结构化正文始终保留在内存，完整全文仅在记录采集完整时可用，不可用时复制全文入口禁用并提示，绝不把截断文件当作全文。活动会话为生成完整报告在内存中保留本次全部记录，不受 `Logger` 20,000 条环形缓冲淘汰影响，内存占用随日志量增长。`sanitize.py` 对导出文本做尽力而为的脱敏（路径、当前用户名和机器名，并清理文件名），不修改实时日志记录；`formatting.py` 统一原始日志与 Markdown 表格/节点/代码围栏转义；`report.py` 依据 `ConversionResult`/`summarize_results()` 与结构化事件生成 Overview、Summary、Issues & Failures、Material Results、Network Changes、Diagnostics 正文（空章节省略），详细日志单独附在全文末尾。`build_full_report()` 保留正文边界，`ReportSnapshot` 同时保存正文与完整文本。
- 缓冲区是线程安全的有界 deque，容量 `DEFAULT_MAX_RECORDS`（20,000）条。满时，新 ERROR/WARN 优先淘汰最旧非关键记录（用扫描游标避免重复扫描）；若全为关键记录则淘汰最旧记录并增加 `dropped_critical`。非关键记录淘汰最旧记录。`dropped` 与 `dropped_critical` 暴露淘汰计数。
- UI 通过单消费者 `drain(after_seq)` API 消费日志，返回新记录、被淘汰的 sequence 与调用方落后超过整个缓冲区或淘汰历史不可用时的 `reset` 信号。`poll(after_seq)` 可用于简单读取。
- `LogViewer` 仅在 Log 标签页可见时每 150 ms 拉取；隐藏时暂停，切回时立即拉取并支持 reset/补齐。`LogModel` 使用同样 20,000 上限，按 sequence 移除被淘汰行，并支持级别/来源/文本过滤、预设、清空/复制与从行选择节点。
- 写入时 `nodes=` 快照经清洗去重，plug 由调用方转换为节点名；最多保留 `MAX_NODES`（50）个名称并附加溢出标记。UI 右键选择只读取 `record.nodes`，不解析消息文本。
- 高频连接循环（如 place2dTexture 到 file）使用 `BuilderContext.connect(..., quiet=True)`，成功连接只记 DEBUG，循环结束后发一条带 nodes 的汇总 DEBUG；失败仍记录带 nodes 的 ERROR。

所有 `except` 处理器必须做可观察操作：记录日志、重新抛出、调用 `report_terminal`，或带显式 `# noqa: silent-fallback <reason>` 标记并仅限连 stderr 都不可用的场景（例如终端回退本身）。core 与 UI 代码禁止直接调用 `print()` 或 `cmds.warning()`，统一使用 `get_logger()`。`scripts/check_no_silent_pass.py` 在 CI 中用 AST 结构检查强制此规则。默认可见级别为 ERROR/WARN/SKIP/INFO，属性级细节使用 DEBUG。

## 扩展模型

### 新增材质类型

创建 `config/material/<NodeType>.json`，其 `material` 块的 `renderer` 必须是已注册且非原生的渲染器，并包含属性映射及可选规则、前置条件、置换与 `metallic_model`。若该渲染器的通用转换能力与已实现 Builder 通道策略已覆盖这些映射，无需修改 Python。运行纯配置/schema 测试、在 Maya 中运行 Log 标签页配置校验，并运行受影响渲染器的 mayapy 套件。

### 新增渲染器

在现有通用能力内，新增渲染器只需配置：

1. 在 `config/renderers.json` 注册渲染器，按需提供 `short_name`、`alpha_is_luminance`、surface/displacement 插槽与 `native_patterns`。
2. 添加至少一个 `renderer` 匹配的 `config/material/*.json`。原生分组可以没有材质配置，但不能作为材质渲染器。
3. 需要时添加该渲染器的凹凸/法线与 CC 配置。非原生渲染器段必须有对应材质配置；CC 文件必须使用 `<node_type>.json` 命名且 schema/编码/算法组合合法；CC 目录在任一项校验失败时整体原子拒绝。
4. 运行配置 schema/loader 测试，并在渲染器插件可用时于 Maya 中运行 Log 标签页校验器。

若渲染器使用现有属性、CC、凹凸/法线、置换、纹理（`file` + `place2dTexture`）、金属度模型及已实现的 Builder 通道策略，无需修改核心 Python 代码。禁止在 Python 中硬编码渲染器名称或属性名；消费方一律查询注册表/配置加载器。

### 需要扩展 Python 与测试的能力

- 超出 `color`、`float`、`roughness`、`normal_bump`、`displacement` 的新 Builder 通道策略或新材质属性，需要扩展 `core/builder/material_builder.py` 及其测试。当前纹理节点固定创建 Maya `file` + `place2dTexture`；渲染器自带纹理节点是已记录的后续扩展点，尚未实现。
- 新 CC 编码、算法、派生输出规则或输出角色语义，需要扩展共享编码类型表、schema/loader 解析、纯 mapping/algorithms/parameters 模块、CC 转换器及其离线测试和颜色校正参考/验证文档。
- 新配置字段必须接入消费方，并有 schema/loader/validator 逻辑和测试；禁止未消费字段。
- 新 Maya 行为必须遵守上述 Maya API 与节点铁律，并让新的事务/回滚路径同时被纯测试与实景测试覆盖。
- 任何域依赖或跨域导入变更都必须有意更新 `tests/test_core_architecture.py`；测试与验证工作流见 [TESTING_zh.md](TESTING_zh.md)（[English](TESTING.md)）。
