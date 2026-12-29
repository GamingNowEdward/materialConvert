# 测试

[English](TESTING.md) | **简体中文**

[返回首页](../README_zh.md)

相关文档：

- 架构：[简体中文](ARCHITECTURE_zh.md) · [English](ARCHITECTURE.md)
- 配置参考：[简体中文](../reference/CONFIGURATION_zh.md) · [English](../reference/CONFIGURATION.md)
- 转换参考：[简体中文](../reference/CONVERSION_zh.md) · [English](../reference/CONVERSION.md)
- 颜色校正参考：[简体中文](../reference/COLOR_CORRECTION_zh.md) · [English](../reference/COLOR_CORRECTION.md)
- 材质验证：[简体中文](../verification/MATERIALS_zh.md) · [English](../verification/MATERIALS.md)
- 颜色校正验证：[简体中文](../verification/COLOR_CORRECTION_zh.md) · [English](../verification/COLOR_CORRECTION.md)

本文档中的所有命令适用于源码检出。`scripts/`、`tests/`、`.github/` 与本地验证资产不包含在用户发行包中。

## 两套独立测试套件

- **纯 Python 套件**（`tests/*.py`）：无需 Maya。`tests/conftest.py` 用 dummy 模块把 `maya.cmds` 打成 stub，使模块能在普通 Python 解释器中导入。Qt 测试使用 PySide6 的 offscreen 平台。该套件在 CI 中运行。
- **mayapy 集成套件**（`tests/mayapy/*.py`）：驱动真实 Maya 内核，执行真实节点创建、连接、着色引擎接线与渲染器插件行为。通过 Maya 的 `mayapy` 可执行文件本地运行，不属于 CI。

`pytest.ini` 设置 `addopts = --ignore=tests/mayapy`，隔离两个套件的收集。`tests/support.py` 初始化 `maya.standalone`，尝试加载机器上存在的渲染器插件（`mtoa`、`redshift4maya`、`vrayformaya`、`lookdevKit`、`RenderMan_for_Maya`），按可用插件泛化过滤，并让每个测试用例从新的空场景开始。

mayapy 套件启动时会打印一行环境摘要：

```
[mayapy] maya=... python=... ocio=... plugins[...]
```

信任一次绿色结果之前必须先读这一行：跳过很多的运行可能没有覆盖插件缺失的渲染器。跨材质转换矩阵与渲染器集成测试在安装对应插件后会自动扩展可用范围。

PySide2、Maya 2024 行为及 Windows 路径行为只由本地 mayapy 套件覆盖；CI 在 Linux 上使用 Python 3.11 与 PySide6。

## 运行测试

### 纯 Python 套件

基本运行：

```
python -m pytest tests/ -v
```

与 CI 等价的 offscreen Qt + 单测超时运行：

```
python -m pytest tests/ -v --timeout=120
```

Linux/macOS shell 在命令前设置 `QT_QPA_PLATFORM=offscreen`。PowerShell 先设置环境变量：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest tests/ -v --timeout=120
```

开发专用依赖来自 `requirements-dev.txt`（`pytest`、`pytest-timeout`、`PySide6`）；发行工具运行时零外部依赖。

### mayapy 集成套件

```
mayapy -m unittest discover -s tests/mayapy -t tests -v
```

- `-t tests` 把 `tests/`（`support.py` 所在目录）加入 `sys.path`；discovery 导入时 `tests/mayapy/__init__.py` 也会插入该目录。
- 插件可用性在导入时查询一次，并由 `support.describe_environment()` 报告。
- `test_isolated_render_threads_live.py` 不会启动真实渲染进程：它用 mock 或一次性场景与 mock 子进程测试线程上限辅助函数、证据解析器、复制安全性和场景准备。

### 启动器冒烟测试

在全新进程中从仓库根目录运行，避免触碰已有工具与窗口：

```
mayapy tests/launcher_smoke.py
```

使用 Maya 的 Qt 绑定模拟外来模块，验证真实启动器的六种启动顺序、窗口替换、`sys.path` 不变以及忙碌窗口拒绝重载。纯套件的 `test_main_entry.py` 用 PySide6 与 stub 的 Maya 命令覆盖相同启动行为。

### 守卫脚本

```
python scripts/check_no_silent_pass.py
```

`check_no_silent_pass.py` 对 `material_convert/core/` 与 `material_convert/ui/` 做 AST 结构检查：每个 `except` 处理器必须记录日志、重新抛出、调用 `report_terminal`/`_report_terminal`，或带显式 `# noqa: silent-fallback <reason>` 标记（仅用于连 stderr 都不可用的场景）；直接 `print()` 和 `cmds.warning()` 调用会被拒绝。

## CI 工作流

`.github/workflows/test.yml` 在推送到 `main` 和 Pull Request 时运行，环境为 `ubuntu-latest` + Python 3.11 + PySide6：

1. 安装 Qt 系统库与 `requirements-dev.txt`；
2. 以 `QT_QPA_PLATFORM=offscreen` 运行 `python -m pytest tests/ -v --timeout=120`；
3. 运行 `python scripts/check_no_silent_pass.py`；
4. 运行 `python scripts/build_release.py --validate-only`。

CI 没有多平台矩阵，不运行 mayapy 套件，也不打包或上传发行产物。`.github/workflows/release.yml` 是下方描述的独立手动/标签发布工作流；`tests/test_release_build.py` 离线覆盖其白名单、校验和、更新日志与工作流断言。

## 测试覆盖

### 纯 Python 套件（`tests/*.py`，CI）

| 领域 | 文件 | 覆盖要点 |
|---|---|---|
| 配置、schema、架构 | `test_config_schema.py`、`test_config_loader.py`、`test_config_validator.py`、`test_core_architecture.py` | 离线 JSON 结构与跨引用校验、loader 原子性与注册表策略、假 Maya 命令下的运行期校验器、AST 依赖/导入守卫、旧扁平模块移除，以及证明离线导入和根 `config/` 解析的干净子进程 |
| 转换与结果模型 | `test_converter.py`、`test_attribute_converter.py`、`test_emission_scale.py`、`test_bump_converter.py`、`test_bump_legacy.py`、`test_displacement_converter.py`、`test_conversion_results.py`、`test_sg_slot_transactions.py`、`test_builder_integration.py`、`test_metallic.py`、`test_texture_stats.py` | 属性传递与反转、黑色归零、`emission_scale` 配置/读取/倍率/四组合/损失告警与快照生命周期、凹凸/法线空间保持、旧内嵌路径法线、置换失败传播、结果分类、着色引擎插槽事务/回滚/冲突、构建器集成、配置驱动的金属度近似与 PNG 统计 |
| 颜色校正 | `test_cc_parameters.py`、`test_cc_mapping.py`、`test_cc_conversion.py`、`test_cc_topology.py`、`test_cc_output_roles.py`、`test_cc_renderman.py` | 纯参数契约、编解码与源/目标规划、模式应用与失败处理、原地拓扑与恢复、配置驱动输出角色、渲染器 CC 配置集成与守卫 |
| 构建器与贴图 | `test_builder_context.py`、`test_material_builder.py`、`test_batch_builder.py`、`test_batch_builder_editing.py`、`test_batch_builder_tab.py`、`test_texture_candidates.py`、`test_texture_scanner.py`、`test_filename_match.py` | 命名/连接、构建链路与 issue、批量构建调度、可编辑扫描模型与 offscreen Qt 表格操作、候选项/分组/构建计划、扫描解析与共用文件名匹配 |
| 色彩空间 | `test_colorspace.py`、`test_colorspace_tab.py` | Name/channel driver、角色解析、匹配状态、证据完整性、应用/重新验证、offscreen Colorspace 标签页行为 |
| 节点工具、日志、UI 与启动 | `test_node_utils.py`、`test_prerequisites.py`、`test_logger.py`、`test_log_model.py`、`test_feedback.py`、`test_busy_guard.py`、`test_main_entry.py` | stub 下的节点工具、前置条件字典、有界 logger 与镜像 UI 模型、best-effort 反馈、重入守卫、真实启动器隔离 |
| 操作报告与历史日志 | `test_operation_report.py`、`test_operation_report_ui.py` | Logger 可选事件/详情与独立 sink、嵌套/重试与会话边界、文件名冲突/未保存与同名场景/目录删除重建、增量写入与刷新（非 DEBUG 立即刷新、DEBUG 0.25 秒节流、无后台定时器）与最终化失败保留部分文件、写入失败单次告警与内存回退、导出文本脱敏、Markdown 表格/节点/围栏转义、混合/全成功/全失败/回滚失败/浮动材质报告、超过 20000 条日志的完整采集、Copy Report/Copy Full Report 菜单与按钮状态、剪贴板失败重试、跨场景/清空实时日志快照隔离、文件删除与写入失败回退、显示过滤不影响报告、Open Log Folder 与 Clear Log 保留磁盘历史、窗口/切换标签不产生文件 |
| 安装器与发行 | `test_installer.py`、`test_release_build.py` | 拖拽安装器对话框、Shelf 标记/更新/保存、部分更新回滚、复制/原地模式与备份、复制更新保留 `logs/` 历史、发行包排除日志与 `.gitignore`、严格白名单 ZIP 与 SHA256 sidecar、更新日志、工作流断言 |

`test_core_architecture.py` 编码 [ARCHITECTURE_zh.md](ARCHITECTURE_zh.md)（[English](ARCHITECTURE.md)）中的域依赖规则，并验证 core 没有导入 UI、没有使用绝对或顶层内部导入。

### mayapy 集成套件（`tests/mayapy/*.py`，本地）

| 领域 | 文件 | 覆盖要点 |
|---|---|---|
| 配置、节点与前置条件 | `test_config_validator_live.py`、`test_node_utils_live.py`、`test_prerequisites_live.py`、`test_node_tools_live.py`、`test_builder_context_live.py` | 真实节点/属性校验与清理、节点识别/创建/选择、材质与属性前置条件、Node Tools 逻辑、构建命名/连接/layeredTexture |
| 转换、CC 与往返 | `test_conversion_matrix_live.py`、`test_conversion_texture_live.py`、`test_conversion_complex_live.py`、`test_conversion_bump_normal_live.py`、`test_conversion_special_live.py`、`test_conversion_alpha_luminance_live.py`、`test_conversion_displacement_live.py`、`test_converter_flow_live.py`、`test_failure_reporting_live.py`、`test_cc_conversion_live.py`、`test_scene_roundtrip_live.py`、`test_pxrsurface_renderman_live.py`、`test_emission_conversion_live.py`、`test_emission_roundtrip_live.py` | 可用渲染器转换矩阵、贴图驱动网络、构建器生成的复杂网络、凹凸/法线与法线空间、glossiness 反转/黑色归零/emission/同渲染器复用、alphaIsLuminance、置换、SG 事务/失败流程、批次隔离/撤销/进度、关键失败与 issue 报告、真实 CC 转换（连接/常量输入、alpha 输出、模式/参数回读、派生/受守卫路径、失败注入、原地链、共享消费方、复用/回滚）、构建-保存-重开-转换往返及渲染器集成（含 RenderMan/PxrSurface）；`emission_conversion_live` 覆盖 OpenPBR 除数/单位开关/读取失败/零值/HDR/贴图/动画/共享 CC/撤销与 PxrSurface→VRay 损失，`emission_roundtrip_live` 覆盖五轮往返的节点创建（含临时创建后删除）与场景差异记录 |
| 构建器与工作流 | `test_material_builder_live.py`、`test_batch_builder_live.py`、`test_material_workflows_live.py` | 已加载渲染器的全部支持通道与链路模式、前置条件、批量构建顺序/进度/撤销、可编辑贴图选择/指派/构建计划与单步撤销 |
| 色彩空间 | `test_colorspace_live.py` | 文件名与通道 driver、使用机器 OCIO 配置的预览/应用、忽略规则 |
| 隔离渲染线程工具 | `test_isolated_render_threads_live.py` | 上限校验、命令/环境契约、hook 幂等与命令改写、证据解析器、保留源场景的场景准备与预检拒绝；不启动真实渲染 |
| 性能基线 | `test_perf_baseline.py` | 固定场景的 `cmds` 调用次数与耗时，以 `[perf]` 行输出；只作比较基线，无硬性通过/失败阈值 |

## 实景验证（本地，不进 CI）

实景验证是本地、非 CI 的活动，只读使用客户端实景场景：

- 不得把场景路径、文件/节点名、本地用户名、机器路径或渲染资产写入仓库、正式文档或提交文件。
- 验证脚本与中间输出放在 Git 忽略的临时工作目录，不进入交付物。
- 原场景及其引用永不保存或修改。每份报告、日志、EXR 与 PNG 预览只写入新建的唯一临时目录。
- 一次性诊断脚本必须显式接收 `--scene` 与 `--out-dir`；verify 步骤另需 `--repo` 或从仓库工作目录运行，保存临时渲染场景时必须显式传 `--camera`。
- 合成参考脚本只本地归档，不写入正式文档。Arnold 合成参考设置会断开默认 `defaultArnoldRenderOptions.imagers` 连接，并要求新建空输出目录。

颜色校正验证的条件、方法、结果与适用范围记录在 [COLOR_CORRECTION_zh.md](../verification/COLOR_CORRECTION_zh.md)（[English](../verification/COLOR_CORRECTION.md)）；材质转换报告见 [MATERIALS_zh.md](../verification/MATERIALS_zh.md)（[English](../verification/MATERIALS.md)）。

## 隔离渲染 CPU 线程上限（硬性约束）

该规则适用于任何渲染，包括探测、标定、预览、批渲染和验收渲染，也适用于主代理和所有子代理。

- **同一机器上所有并发工作的 CPU 渲染线程总数不得超过 20。** 单任务把上限设为 20。并发时由主代理为每个任务分配正整数预算，所有同时运行任务的分配之和不得超过 20。禁止自动或使用全部核心。
- 仅能通过当前进程、子进程环境或隔离场景副本设置上限，禁止修改用户偏好或原场景。
- 启动前核对线程预算与设置；每次实渲后必须从渲染器所需证据中核实实际线程数。若无法确认限制、缺少证据或观测值超过分配预算：暂停启动新渲染并向用户反馈。
- 场景属性回读、hook 安装与命令行参数只是预检，永远不能替代实际渲染证据。

| 渲染器 | 限制方式 | 必须取得的实渲证据 |
|---|---|---|
| V-Ray（Maya 2024） | CLI：`Render.exe -r vray -threads <N> "isolated_scene.ma"`，`-threads <N>` 位于 `-r vray` 之后、场景路径之前。在隔离场景副本上设置 `vraySettings.sys_max_threads = <N>`；`0` 表示自动，禁止使用。CLI 会移除该属性的渲染层覆盖，因此仅可用于隔离副本。场景属性方式已实渲验证；CLI 参数已对照渲染器描述 XML 核对。 | 每个渲染帧输出 EXR 的元数据字段 `vrayInfo/threads`：用 `oiiotool.exe --info -v "frame.exr"` 读取并用 `Select-String 'vrayInfo/threads'` 筛选；其值必须等于分配预算（`N <= 20`）。 |
| Arnold（Maya 2024） | CLI：`Render.exe -r arnold -ai:threads <N> "isolated_scene.ma"`（参数定义来自渲染器描述 XML）。在隔离场景副本上先设置 `defaultArnoldRenderOptions.threads_autodetect = 0`，再设置 `defaultArnoldRenderOptions.threads = <N>`。同时使用 CLI 与场景属性时，已在 22 张 EXR 中核实 `arnold/threads=20`。 | 每个渲染帧输出 EXR 的元数据字段 `arnold/threads`：用 `oiiotool.exe --info -v "frame.exr"` 与 `Select-String 'arnold/threads'` 检查；所有数值都必须在分配预算内。 |
| Redshift（2027.1.0） | 在传给渲染子进程的环境中设置 `env["REDSHIFT_CPUAFFINITY"] = "<N>"`，绝不修改用户偏好或原场景。 | 渲染日志行 `Various systems will use up to <N> threads`；每一处出现都必须不超过预算。已有 24 次 CUDA 渲染确认此 CPU 辅助线程限制。纯 CPU 后端未验证，不能据此认定纯 CPU 渲染生效。 |
| RenderMan for Maya（Maya 2027，`Render.exe` 批渲染） | 批渲染路径不会转发 `rfmRenderThreads` 偏好。在隔离场景副本中，把自包含的 Python hook MEL 写入所有存在的 `defaultRenderGlobals.preRenderMel` 与 `preMel` 属性并逐项回读；两者都不存在或任一回读不符时停止。Hook 仅在隔离渲染进程内包装一次 `rfm2.render.rman_cmd`，对 `render` 命令追加 `-numThreads <N>`。已有 `-numThreads`/`-t` 值必须一致；一致则不重复追加，冲突或无法解析则停止。相同上限重复安装是幂等的；不同上限会停止而不会嵌套包装。从 `RMANTREE`/`RFMTREE`/`MAYA_PLUG_IN_PATH`/`MAYA_RENDER_DESC_PATH` 或插件路径解析 `etc/rendermanRenderer.xml`，并把其目录加入子进程 `MAYA_RENDER_DESC_PATH`；找不到描述文件时拒绝启动。 | 渲染日志必须至少包含一条匹配 `Rendering with ... N render threads` 的行，且**所有**观测到的 `N` 都不得超过分配预算。hook installed 与命令 marker 数值也必须不超过预算。缺少该行或任一数值超限即失败；MEL 回读、hook 确认或命令参数本身不足以作为证据。 |

### 线程上限工具与命令

`scripts/isolated_render_threads.py` 是独立脚本（只有准备/启动场景时使用 Maya 模块，其余为标准库）。它不导入其他项目、不修改 `sys.path`，也不包含硬编码的机器安装路径。它支持 `mel`、`prepare`、`verify`、`check-exr` 和 `run`：

```
mayapy scripts/isolated_render_threads.py prepare --source-scene <source.ma> --work-dir <new-work-dir> --limit 20 --renderer <renderer> --report <report.json>
python scripts/isolated_render_threads.py verify --renderer <renderman|redshift> --limit 20 --file <render.log>
python scripts/isolated_render_threads.py check-exr --renderer <arnold|vray> --limit 20 --exr <frame.exr>
python scripts/isolated_render_threads.py mel --limit 20
python scripts/isolated_render_threads.py run --report <report.json> --render-exe <Render.exe> --log <render.log> --exr <frame.exr>
```

- `prepare`（在 `mayapy` 下运行）：把源场景逐字节复制到新运行目录，核对前后 SHA-256，仅打开副本且禁用脚本节点，只在副本上应用回读设置或预渲染 hook，保存 `<stem>_isolated.ma`，并写出 JSON 报告，包含源/副本/隔离场景哈希、上限、渲染器、回读、hook 数据与所需证据类型。已存在的运行目录会被拒绝，源场景发生变化则失败。
- `run` 重新校验 Prepared 报告 schema/status/limit、源与隔离场景哈希、回读/预检数据，在启动前解析 RenderMan 描述目录，构造 `Render.exe` 命令并把线程参数放在场景路径之前，写入日志并持续监控。日志监控期间若观测到超过上限的日志线程数即杀掉进程树；Arnold 与 V-Ray 的线程数在进程结束后从输出 EXR 元数据检查。启动失败、超时、非零退出、源场景变化、实际证据缺失或超限都会使运行失败。
- `verify` 校验 RenderMan/Redshift 日志；`check-exr` 通过 `oiiotool` 校验 Arnold/V-Ray EXR 元数据；`--oiiotool` 可选择工具可执行文件。Arnold/V-Ray 使用 `run` 时必须提供 `--exr`，以便检查实际输出元数据。
- 该脚本的 live 测试只使用假进程或场景准备，不启动 `Render.exe`；脚本有意不进入 CI。

## 发行包与安装器验证

本地构建并验证严格白名单发行包（不涉及渲染）：

```
python scripts/build_release.py --validate-only
python scripts/build_release.py --output dist
python scripts/verify_release_package.py --archive dist/materialConvert_v1.1.2.zip
```

`build_release.py --validate-only` 只审计不写文件：

- 白名单成员：必需根文件（`install.py`、`main.py`、`VERSION`、`README.md`、`LICENSE`）、图标、`material_convert/**/*.py`、`config/**/*.json`、`docs/**/*.md` 与文档图片；拒绝符号链接/reparse point、缓存文件/目录、嵌套压缩包、凭据文件名、大小写不敏感重名及不安全成员路径；
- UTF-8 文本、JSON 语法与重复键、PNG CRC/chunk/尺寸、WebP chunk 与元数据限制；
- 敏感内容扫描：个人/本地机器标记、绝对路径、UNC/file URI、临时/用户目录引用、私钥与凭据，包括 PNG 文本元数据；
- 每对 docs Markdown 的双语配对、包内相对 Markdown 链接与锚点，禁止绝对/反斜杠链接；
- `VERSION` 与 `material_convert.__version__` 一致，且 `CHANGELOG.md` 中存在该版本的非空章节。

`build_release.py --output dist` 重复校验，生成带单一顶层 `materialConvert/` 目录的确定性 ZIP，验证 ZIP 成员/CRC/内容，写出 `.sha256` sidecar；除非传入 `--force`，否则拒绝覆盖已有输出。`--tag <vX.Y.Z>` 核对标签与 `VERSION`；`--release-notes [--notes-output <file>]` 提取该版本的更新日志章节。

`verify_release_package.py` 只用合成临时目录和一次性 `MAYA_APP_DIR` profile；绝不触碰用户 profile、场景、渲染器插件或渲染。它把压缩包解压到带空格与非 ASCII 字符的路径，启动 mayapy 子进程加载 `main.py`，核对 `sys.path` 不变且所有 `material_convert` 模块与配置目录都来自解压源，用内存 Shelf 适配器完成复制安装事务，检查安装文件及无缓存目录，删除解压源，再用第二个全新 profile 进程加载已安装副本，确认模块/配置来自副本且源已删除。通过 `--mayapy <mayapy>` 或设置 `MAYAPY` 指定解释器；`--report <file>` 可按需写出 JSON 报告。

`.github/workflows/release.yml` 面向手动 `workflow_dispatch` 与 `v*` 标签运行，默认 `contents: read`。build job 运行离线测试、静默日志守卫、标签/源码校验，构建压缩包与校验和，提取 release notes 并上传 artifact。publish job 仅在 `v*` 标签下运行且拥有 `contents: write`，下载 artifact，核对 `VERSION` 等于标签、校验和与更新日志章节，并创建草稿 GitHub Release。`test_release_build.py` 离线断言打包与工作流规则。

## 手动 UI 检查清单（CI 无法自动化）

在改动 UI 或场景接线后，在 Maya 中执行：

1. 双 SG 材质注入 surface 与 displacement 连接失败：已触碰的 SG 接线被恢复，结果显示失败，一次撤销可回滚整批。
2. 跨渲染器共享的非默认 layeredTexture/CC 链：先保存；替换重定向全部下游插槽（源与未选中的共享消费方），断开旧链接，保留旧 CC 与中间节点，不创建克隆或补偿节点。后续材质失败只回滚该材质的 CC 接线并上报失败，之前成功材质保持；批次撤销恢复整批。
3. object-space 法线转换：支持的目标保持空间开关；不支持的目标报告问题而不是静默丢弃。
4. 旧版内嵌路径法线节点：无 `place2dTexture`、p2d 创建失败、UV 部分失败、失败后重试以及已存在同名 file 节点都能被处理并上报。
5. Batch Builder 目录包含重复 Roughness 与 Glossiness 通道：冲突行可见，Skip Materials With Conflicts 会跳过它们；编辑/撤销正常，重新扫描仅在确认后丢弃编辑。
6. 批次进行中重复点击、切换标签页并提交、关闭窗口以及注入异常：不发生重入，按钮与进度恢复。
7. 启动场景：缺失 `__file__`、外来 `__file__`、残留 `main` 模块、已有其他工具导入 `core`/`ui`，以及忙碌时重载——正确根目录加载且忙碌窗口不被重载。
8. Colorspace：重新验证时跳过过期建议；不完整的仅通道证据降级为 `AMBIGUOUS`；打开 Log 不改变 Maya 选择，右键 Select Node 只选择记录的节点。
9. Log 标签页：隐藏时暂停轮询、显示时补齐；被淘汰的行从表格移除；Config Validation 将不可用插件记为 SKIP 而非 ERROR；Clear Log 不删除历史报告，Open Log Folder 打开当前场景目录。
10. Converter 的 Copy Report：首次转换前/转换中禁用，完成后主按钮复制正文并与文件正文一致，Copy Full Report 含完整 DEBUG，Open Report/Open Log Folder 打开报告文件和本次报告目录；文件被删除或写入失败时从内存复制正文，剪贴板失败提示并可重试。

## 开发工作流

1. 修改代码后通过 Shelf 重新运行根目录 `main.py`；若模块缓存仍过期，关闭窗口后重跑。
2. 运行纯套件（`python -m pytest tests/ -v --timeout=120`，使用 offscreen Qt）。
3. 运行 `python scripts/check_no_silent_pass.py`。
4. 运行本地 mayapy 套件（`mayapy -m unittest discover -s tests/mayapy -t tests -v`）并阅读 `[mayapy]` 环境行。
5. 运行 `python scripts/build_release.py --validate-only`；仅在检查发行打包时才构建并验证发行压缩包。
6. 交付前确认 `.py` 文件不含中文字符：
   `git grep -nP '[\x{4e00}-\x{9fff}]' -- '*.py'` 必须无输出。
