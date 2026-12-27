# 颜色校正转换规格

[English](COLOR_CORRECTION.md) | **简体中文**

<a id="cc"></a>

## 概述

颜色校正（Color Correction，下文简称 **CC**）是串接在材质属性上游的工具节点链。转换把源链翻译为通用参数，创建目标渲染器的 CC 节点，写入并验证可表示参数，再原地改写网络。它不是简单的属性复制：单位、编码、算法族、输出角色和参数守卫都因节点而异。

```text
源 CC 链 -> 源模式 -> 解码通用参数与守卫
-> 目标模式选择 -> 创建目标 CC / 写入模式与参数
-> 传递输入 -> 重定向下游边 / 断开旧连接 -> 接线目标材质
```

转换由配置驱动。渲染器名称、节点类型、属性名、模式、编码、算法、守卫和输出角色均来自 `config/colorCorrection/` 与 `config/renderers.json`，Python 不硬编码这些名称。在已有渲染器下新增节点通常只需添加 `<node_type>.json`；新增 CC 编码或算法仍需修改代码与测试。字段与校验见[配置参考](CONFIGURATION_zh.md#cc-node-config)。

> **转换前先保存场景。** 跨渲染器 CC 替换会原地改写原始网络，并可能影响共享同一 CC 的未选中材质。同渲染器转换保持既有 CC 链不变。

<a id="cc-nodes"></a>

## 节点配置、模式与输入输出

每个渲染器有一个 `default_target: true` 的节点配置；它是转换目标，也是 Builder 使用的默认 CC。源识别使用任意已配置 CC 节点的加载节点类型。

| 节点（渲染器） | Node type | 插件 | 输入 | 主输出 | 配置的 `output_roles` | 输入遮罩 | 识别的源模式 | `target_modes`（按顺序） |
|---|---|---|---|---|---|---|---|---|
| Maya | `colorCorrect` | `lookdevKit` | `inColor` | `outColor` | red `outColorR`、green `outColorG`、blue `outColorB`、alpha `outAlpha` | — | `default` | `default`（全部映射仅检测/报告） |
| Arnold | `aiColorCorrect` | `mtoa` | `input` | `outColor` | red `outColorR`、green `outColorG`、blue `outColorB`、alpha `outAlpha` | — | `default` | `default` |
| Redshift | `RedshiftColorCorrection` | `redshift4maya` | `input` | `outColor` | red `outColorR`、green `outColorG`、blue `outColorB`（无 alpha） | — | `default`、`updated` | 仅 `default` |
| V-Ray | `VRayColorCorrection` | `vrayformaya` | `texture_map` | `outColor` | red `outColorR`、green `outColorG`、blue `outColorB`、alpha `outAlpha` | — | `standard`、`advanced_gain`、`advanced_fstops`、`advanced_printer`（不支持） | `advanced_gain`、`standard` |
| RenderMan | `PxrColorCorrect` | `RenderMan_for_Maya` | `inputRGB` | `resultRGB` | red `resultR`、green `resultG`、blue `resultB`（无 alpha） | `inputMask` | `default` | `default` |

模式识别要求精确匹配全部 `when` 条件；转换器从不猜测默认模式。源模式匹配与目标模式选择相互独立：未列入 `target_modes` 的模式仍可作为源模式解码。

| 节点 | 模式 | `when` 条件 | 可作源 | 位于 `target_modes` |
|---|---|---|---|---|
| Maya、Arnold、RenderMan | `default` | 无 | 是 | 是 |
| Redshift | `default` | `xsiMode=false`、`updatedMode=false` | 是 | 是（唯一模式） |
| Redshift | `updated` | `xsiMode=false`、`updatedMode=true` | 是 | 否 |
| V-Ray | `standard` | `lightness_mode=0` | 是 | 是（第二选择） |
| V-Ray | `advanced_gain` | `lightness_mode=1`、`adv_exposure_mode=0` | 是 | 是（第一选择） |
| V-Ray | `advanced_fstops` | `lightness_mode=1`、`adv_exposure_mode=1` | 是 | 否 |
| V-Ray | `advanced_printer` | `lightness_mode=1`、`adv_exposure_mode=2` | 否：`unsupported_reason` -> `unsupported_mode` WARN | 否 |

Redshift `xsiMode=true` 不匹配任何模式（`no_mode_match`）。源模式缺失、受驱动、无法读取、无匹配、有歧义或不支持时记 WARN `issues`（`switch_missing`、`switch_driven`、`switch_read_failed`、`no_mode_match`、`ambiguous_mode`、`unsupported_mode`），不推导源参数，但仍继续目标模式选择与目标 CC 接线。目标模式配置或开关失败为 critical，见[失败分类](#cc-failure)。

<a id="cc-parameters"></a>

## 通用参数

| 通用参数 | 含义 | 类型 | 中性值 | 重复映射合并 |
|---|---|---|---|---|
| `gain` | RGB 亮度倍率 | RGB | `(1, 1, 1)` | 相乘 |
| `offset` | RGB 加性偏移 | RGB | `(0, 0, 0)` | 相加 |
| `gamma` | Gamma/色调曲线指数 | float | `1` | 仅单值 |
| `contrast` | 对比度曲线量 | float | `1` | 仅单值 |
| `contrast_pivot` | 对比度保持固定的灰度 | float | 无（`null`） | 仅单值 |
| `saturation` | 饱和度倍率 | float | `1` | 仅单值 |
| `hue` | 色相旋转角度（度） | float | `0` | 仅单值 |

中性参数不写入，仅记 DEBUG。重复的 `gain` / `offset` 映射按上表合并；其他参数在配置校验阶段拒绝重复映射。仅当对比度非中性时 `contrast` 与 `contrast_pivot` 才作为一个整体求值；孤立的 pivot 被忽略。运行时比较使用 float32 容差 `1e-6`；范围边界使用 `1e-9` 表示容差。

<a id="cc-gain"></a>

### Gain

| 节点 / 模式 | 原生属性与编码 | 语义 | 守卫与写入策略 |
|---|---|---|---|
| Maya `default` | `valGain`，`broadcast_float`，range `[0, ∞)` | 标量广播为 RGB | `writable: false`：非中性值报 `not_writable`，永不写入 |
| Arnold `default` | `multiply`，`identity_rgb`；`exposure`，`pow2_stops` | 重复贡献相乘：`gain = multiply × 2^exposure` | 两者均可写，无 `range` / `accepts`；目标写入选中路径，并把其他精确 gain 路径重置为原始中性值（`multiply=(1,1,1)` 或 `exposure=0`） |
| Redshift `default` | `level`，`broadcast_float` | 标量广播为 RGB | 可写，无 `range` / `accepts`；负 `Level` 不由此配置拒绝（目标 range 或 Maya 硬边界可能稍后拒绝写入） |
| Redshift `updated` | `level`，`broadcast_float` | 标量广播为 RGB | 可写；`accepts.range: [0, ∞)` 以 `out_of_scope` 拒绝负 `Level` |
| V-Ray `standard` | 无映射 | — | 非中性 gain 报 `not_mapped`；源端 `requires` 可使用合同中性值 `1` |
| V-Ray `advanced_gain` | `adv_brightness`，`broadcast_float`，range `[-10, 10]` | 标量广播为 RGB | 可写；原生 raw 范围在编码与回读时核对 |
| V-Ray `advanced_fstops` | `adv_brightness`，`pow2_stops`，range `[-10, 10]` | 曝光档位：`gain = 2^stops`；编码要求统一 gain > 0 | 仅源侧解码（该模式不是目标模式）；可写 |
| RenderMan `default` | `rgbGain`，`uniform_rgb`，`accepts.range: [0, ∞)`；`exposure`，`pow2_stops` | 重复贡献相乘：`gain = rgbGain × 2^exposure` | 两者均可写；目标写入选中路径并重置其他精确 gain 路径；非统一或负值无法通过守卫 |

<a id="cc-offset"></a>

### Offset

| 节点 / 模式 | 原生属性与编码 | 守卫与写入策略 |
|---|---|---|
| Maya `default` | `colOffset`，`identity_rgb` | `writable: false`（非中性值报 `not_writable` WARN） |
| Arnold `default` | `add`，`identity_rgb` | 可写，无 `range` / `accepts` |
| Redshift `default` / `updated` | 无映射 | 目标报 `not_mapped`；源模式没有 offset 参数 |
| V-Ray `standard` | `brightness`，`broadcast_float`，range `[-1, 1]` | 可写 |
| V-Ray `advanced_gain`、`advanced_fstops` | `adv_offset`，`broadcast_float`，range `[-2, 2]` | 可写；`advanced_fstops` 作为模式仅作源 |
| V-Ray `advanced_printer` | 无映射（不支持模式） | — |
| RenderMan `default` | `outputMin`，`uniform_rgb`，`accepts.range: [0, ∞)`；派生 `outputMax`，`shift_rgb` 值 `1.0` | 可写；要求统一非负标量 offset。源读取时链接的 `outputMax` 必须存在、可读且在容差内等于 `outputMin + 1`，否则 `offset` 以 WARN 失败并标记不可用。目标同时写 `outputMin` 与 `outputMax = outputMin + 1` |

<a id="cc-gamma"></a>

### Gamma

Gamma 必须严格为正；非正值在归一化/解码/编码时报 `gamma_non_positive`。

| 节点 / 模式 | 原生属性与编码 | 守卫与写入策略 |
|---|---|---|
| Maya `default` | 无映射 | — |
| Arnold `default` | `gamma`，`identity_float`，range `[0, ∞)` | 可写；`accepts.values: [1.5, 2.0]`，`accepts.requires`：`gain ∈ {1.0, 1.25, 2.0}`、`saturation = 1.0`、`offset = 0.0`、`contrast = 1.0`、`hue = 0.0`；其他值报 `out_of_scope` 或 `unsupported_combination` |
| Redshift `default` | `gamma`，`identity_float`，range `[0, 100]` | `writable: false`（非中性值报 `not_writable` WARN） |
| Redshift `updated` | `gamma`，`identity_float`，range `[0, 100]` | 可写；`accepts.values: [1.5, 2.0]`，`accepts.requires.gain: [1.0, 1.25, 2.0]` |
| V-Ray `advanced_gain` | `adv_contrast`，`identity_float`，range `[0.01, ∞)`，`target_only: true` | 从不作为源 Gamma 读取。目标写入派生组：`adv_contrast = gamma`、`adv_base = 1.0`、`adv_brightness = gain ** gamma`。守卫：`accepts.values: [1.5, 2.0]`，`accepts.requires`：`gain ∈ {1.0, 1.25, 2.0}`、`offset = 0.0`。它与对比度映射共用 `adv_contrast` |
| V-Ray `standard`、`advanced_fstops` | 无映射 | — |
| RenderMan `default` | `gamma`，`uniform_rgb_float`，range `[0, ∞)` | 可写；要求 RGB 各分量相等（统一标量控制，不是自由 RGB 曲线）；无额外 `accepts` 值/组合守卫；该节点接受任意正统一 gamma |

V-Ray `advanced_gain` 的 Gamma 组与对比度路径都占用 `adv_contrast`：对比度映射要求 `gamma = 1.0` 中性；受守卫的 Gamma 写入通过派生 `adv_brightness` 占用 gain，而不是另写一份直接 gain。同一个目标节点无法同时表示这两种操作。

<a id="cc-contrast"></a>

### 对比度与对比度中心

| 节点 / 模式 | 原生对比度属性与编码 | Pivot | 算法 | 守卫与写入策略 |
|---|---|---|---|---|
| Maya `default` | 无映射 | — | — | — |
| Arnold `default` | `contrast`，`identity_float` | `contrastPivot`，`identity_float` | `linear` | 两者均可写；无 `range` / `accepts`；目标线性对比度要求源 pivot 匹配（可写动态 pivot） |
| Redshift `default` / `updated` | `contrast`，`scale2_float`，range `[0, 1]` | 固定 `0.5` | `linear` | 两个模式均 `writable: false`（仅检测/报告） |
| V-Ray `standard` | `contrast`，`identity_float`，range `[0, 2]` | 固定 `0.5` | `linear` | 可写；源 pivot 固定为 `0.5`；源 pivot 不为 `0.5` 时对此目标报 `pivot_mismatch` |
| V-Ray `advanced_gain` | `adv_contrast`，`power_contrast_float`，range `[0.01, ∞)` | 派生 `adv_base`，由 `contrast_pivot` 经 `parameter_copy` 写入 | `power` | 可写；`accepts.range: [0.01, ∞)`、`accepts.requires.gamma: [1.0]`；源 pivot 从链接的 `adv_base` 读取并核对范围，必须为正；目标写 `adv_contrast` 与派生 `adv_base = contrast_pivot` |
| V-Ray `advanced_fstops` | `adv_contrast`，`identity_float`，range `[0.01, ∞)` | 无 | `power` | `writable: false`；仅源模式 |
| RenderMan `default` | `contrast`，`power_contrast_rgb`，range `[-1, 1]` | `contrastPivot`，`uniform_rgb_float` | `power` | 两者均可写；对比度对解码后的通用 scale 使用 `accepts.range: [0.01, ∞)`；pivot 必须 RGB 分量相等且严格为正；pivot 没有单独 `range` / `accepts` |

**归一化幂曲线。** 算法为 `power` 的专用 `power_contrast_rgb` / `power_contrast_float` 映射在 `writable` 为 true 且全部守卫通过时属于精确可写映射。RenderMan 原始对比度 `raw` 按 `F_LOG_HALF = -0.30102999566` 解码为通用对比度 scale：`raw = 0` 是显式恒等分支，返回 `1.0`；否则先把 `raw` 限制在 `[-1, 1]`，计算 `C = min(raw × 0.5 + 0.5, 0.999)`、`P = ln(1 - C) / F_LOG_HALF`，通用 scale 为 `1 / P`；`C <= 0` 或 P 非正/非有限报 `out_of_scope`。编码为逆运算：`P = 1 / scale`、`C = 1 - exp(P × F_LOG_HALF)`、`raw = 2 × C - 1`；`scale = 1` 为中性值，编码结果约为 `-0.480111`。V-Ray `power_contrast_float` 直接以通用 scale 作为 `adv_contrast`。没有归一化幂曲线编码的旧式通用 `power` 映射仍报 `approximate_rule`，仅检测。对比度转换不插入辅助节点或补偿节点。

**算法与 pivot 规则。**

- 源与目标算法族必须已知且一致。源端 `unknown` 报 `algorithm_mismatch`；目标端 `unknown` 报 `unsupported_algorithm`；不同算法族报 `algorithm_mismatch`。
- 线性对比度仅在源、目标同为线性且 pivot 匹配时可写：目标 `fixed_pivot` 必须等于源通用 pivot（否则 `pivot_mismatch`），或由可写目标 pivot 映射接收。线性对比度既无 `fixed_pivot` 也无 pivot 映射属于无效配置；动态 pivot 需要 `contrast_pivot` 映射。
- 中性对比度不读取、不校验也不写其 pivot。对比度非中性时，动态源 pivot 失败（缺失、受驱动、读取失败、非正、链接属性不匹配）会阻止对比度；目标 pivot 守卫失败报告 pivot 并阻止对比度。对比度守卫失败同时移除关联 pivot，避免写入孤立 pivot。`fixed_pivot` 使用声明的常量，不要求也不校验动态 pivot 映射。
- Redshift 两个模式的对比度都仅检测，因为其固定斜率线性曲线经测量无法同时复现 Redshift `updated` 的端点和中间调；见[验证报告](../verification/COLOR_CORRECTION_zh.md#cc-results)。因此非中性 Redshift 源对比度报 `not_writable`，不进入通用参数。

<a id="cc-saturation"></a>

### 饱和度

通用饱和度中性值为 `1`。带 `+1` 偏移的编码存储 `raw = common - 1`（例如 raw `0` 为中性）。

| 节点 / 模式 | 原生属性与编码 | 算法 | 守卫与写入策略 |
|---|---|---|---|
| Maya `default` | `satGain`，`identity_float`，range `[0, ∞)` | `unknown` | `writable: false`（`not_writable`） |
| Arnold `default` | `saturation`，`identity_float`，range `[0, ∞)` | `hsv_scale` | 可写；`accepts.range: [0, 1]`；`S > 1` 与 `S < 0` 报 `out_of_scope` |
| Redshift `default` | `saturation`，`identity_float`，range `[0, 65536]` | `hsv_scale` | `writable: false`（`not_writable`） |
| Redshift `updated` | `saturation`，`identity_float`，range `[0, 65536]` | `hsv_scale` | 源端可写，`accepts.range: [0, 1]`；目标 Redshift 只用 `default` 模式，其 saturation 为 `writable: false`，因此饱和度从不写入 Redshift 目标 |
| V-Ray `standard` | `saturation`，`plus_one_float`，range `[-1, 1]` | `midpoint_scale` | 配置中目标可写，但算法族必须匹配 `midpoint_scale` 源；现有其他渲染器源使用 `hsv_scale` 或 `unknown`，所以跨渲染器饱和度报 `algorithm_mismatch` 或 `unsupported_algorithm` |
| V-Ray `advanced_gain`、`advanced_fstops` | `saturation`，`plus_one_float`，range `[-1, 1]` | `unknown` | `writable: false`（`not_writable`） |
| RenderMan `default` | `hsv` 分量 1，`hsv_saturation` | `hsv_scale` | 可写；`accepts.range: [0, 1]`；`hsv` 向量 value 分量（分量 2）必须保持中性 `1.0`；非统一值报 `out_of_scope`，非中性分量 2 在解码时拒绝 |

`hsv_saturation` 解码分量 1，编码为 `(hue_turns = 0, saturation S, value = 1)`。当色相与饱和度同时写入 RenderMan `hsv` 时，按分量的写操作合并为一次 `(hue_turns, S, 1.0)` 向量写入。

**饱和度方向策略与证据。** 正式转换器有意不从 Redshift `updated` 或 Arnold 源向 V-Ray 写入非中性饱和度；保留其他可表示参数与接线并记录 WARN issue。这两个被跳过的方向证据等级不同。Redshift `updated` → V-Ray 的跳过有渲染色卡实测依据：`Saturation = 0.7`、`Level = 2` 时直接写 `S − 1` 的 MaxAE 约为 0.1862，已测单节点联合拟合方案中最低仍约为 0.1535，两者均超过 0.05。Arnold → V-Ray 的跳过仅基于算法推断与离线规划（两者源均声明 `hsv_scale`；V-Ray `standard` 报 `algorithm_mismatch`，`advanced_gain` 报 `unsupported_algorithm`）；不存在 Arnold → V-Ray 的色卡对照渲染，不能把 Redshift 数值引用为 Arnold 实测值。见[验证报告](../verification/COLOR_CORRECTION_zh.md#cc-saturation-directions)。

<a id="cc-hue"></a>

### 色相

经典 `hue_degrees` 解码为 `degrees = (raw - center) × 360 / period`；编码计算 `raw = center + degrees × period / 360`，通过加减整数个目标周期留在硬 `range` 内，并选择最接近 `center` 的代表值。没有范围时保留换算值；若范围内无代表值，编码报 `hue_unreachable` 且不写入。

| 节点 / 模式 | 原生属性 | 编码 | `period`（原始单位/圈） | `center` | 硬范围 | 算法 | 写入策略 |
|---|---|---|---|---|---|---|---|
| Maya `default` | `hueShift` | `hue_degrees` | 360 | 0 | `[0, ∞)` | `unknown` | `writable: false`（`not_writable`；范围无有限硬上限） |
| Arnold `default` | `hueShift` | `hue_degrees` | 1 | 0 | 无 | `hsv_rotation` | 可写，无 range |
| Redshift `default` / `updated` | `hue` | `hue_degrees` | 360 | 0 | `[0, 360]` | `hsv_rotation` | `writable: false` |
| V-Ray `standard` | `hue_shift` | `hue_degrees` | 360 | 0 | `[-180, 180]` | `hsv_rotation` | 可写 |
| V-Ray `advanced_gain`、`advanced_fstops` | `hue_shift` | `hue_degrees` | 360 | 0 | `[-180, 180]` | `hsv_rotation` | `writable: false` |
| RenderMan `default` | `hsv` 分量 0 | `hsv_hue_turns` | 圈（raw = 度 / 360） | 0 圈 | 分量无 range | `hsv_rotation` | 可写；要求向量 value 分量 `1.0` |

示例：通用 `hue = 90°` 编码为 Arnold `hueShift = 0.25`、V-Ray `hue_shift = 90`、RenderMan `hsv[0] = 0.25`；`hue = 270°` 编码为 Arnold `0.75`、V-Ray `-90`（`[-180, 180]` 内最接近中性的代表值）、RenderMan `0.75`。算法 `hsv_rotation` 必须一致；未知或不匹配的算法族报 `unsupported_algorithm` / `algorithm_mismatch`。

<a id="cc-guards"></a>

## 守卫、可用性与写入策略

三种限制不能混淆：

- 原生 `range` 约束编码、回读和目标范围核对时的 raw 属性值；Config Validation 还会核对其不超过 Maya 属性硬边界。源读取依赖 `accepts` 与值解码，不做 raw 范围预检查。
- `accepts` 约束解码后的通用值与组合：`range`（`out_of_scope`）、`values`（`out_of_scope`）、`requires`（`unsupported_combination`）。它在源解码时评估，并在规划阶段对目标候选映射再次评估。
- `writable: false` 标记仅检测/报告的映射：非中性源值报 `not_writable`，不进入通用参数；目标永不写入该映射。`algorithm: unknown` 报 `unsupported_algorithm`；旧式通用 `power` 报 `approximate_rule`。专用归一化幂曲线编码在可写且守卫通过时属于精确映射。

`accepts` 不是全部边界。转换还要求算法族已知且一致、目标模式可表示、编码范围可核对、链接 `derived` 属性有效以及输出角色可用。

<a id="cc-parameter-availability"></a>

### `accepts.requires` 的参数可用性

源解码同时返回可用通用参数与不可用参数集合。失败参数在目标规划中绝不被重新当作中性值；各候选目标模式基于同一不可用集合独立评估，失败不会在模式之间泄漏。

| 源端参数状态 | `requires` 依赖结果 |
|---|---|
| 显式中性 | 使用合同中性值 |
| 源模式未声明，但合同有中性值 | 允许中性兜底 |
| 缺失且无中性值（例如 `contrast_pivot`） | 依赖不满足 |
| 声明的属性缺失（`missing_attribute`） | 不可用 |
| 读取失败（`read_failed`） | 不可用 |
| 属性受上游节点驱动（`driven`） | 不可用 |
| `writable: false` 映射上的非中性值（`not_writable`） | 不可用 |
| 被 `accepts` 守卫拒绝（`out_of_scope` / `unsupported_combination`） | 不可用 |
| 其他显式解码/映射失败（形状、非有限、`gamma_non_positive` 等） | 不可用 |
| 链接的派生源缺失、受驱动、不可读或不一致（`shift_rgb` / `parameter_copy`） | 所属参数报 WARN 并不可用 |

当重复的 `gain` 或 `offset` 映射对应多个源属性且只有部分贡献失败时，有效贡献仍会合并，合并值保持可写，但该参数标记为不可用，使依赖它的 `requires` 检查报 `unsupported_combination`。显式失败会经 `requires` 传播；求值与声明顺序无关，每个失败参数在每个材质、每个目标下只报告一次。

<a id="cc-planning"></a>

## 目标模式选择与写入顺序

1. 对 `target_modes` 中每个模式，用同一组解码通用参数与不可用集合独立评估。若全部必需通用参数都受支持，该模式为**完整**（仅当 `contrast` 存在时才要求 `contrast_pivot`）。优先选择 `target_modes` 中第一个完整模式；否则选择支持参数最多的模式，平手保留靠前者。失败参数会从该模式支持集合移除，阻止依赖 `requires` 检查并影响计数；失败不泄漏到其他候选。返回给材质的是选中模式的问题列表。
2. 缺少目标模式配置或无可用目标模式时报 `mode_configuration_failed`（critical）。不猜测目标模式。
3. 创建目标 CC 节点，命名为 `{源 CC 名}_{渲染器缩写}`，缩写来自 `config/renderers.json` 的 `short_name`（例如 `cc_test_color_rs`、`CC_sofa_sss_ai`；RenderMan 使用 `rm`）。创建失败报 `node_create_failed`（critical）。
4. 按 `when` 顺序写入模式开关，逐个回读并验证最终值匹配选中模式。任一写入、回读或验证失败报 `mode_switch_failed` / `mode_verify_failed`（critical）。
5. 按模式 `params` 顺序写入可表示的非中性参数。同一通用参数有多个精确映射时，先把其他路径写成原始中性值，再写选中路径。由其他映射的 `derived` 规则生成的属性不重复写入：若直接映射的属性由选中的派生规则提供，则跳过该直接写入。同一原生向量上的向量分量编码（`hsv_hue_turns`、`hsv_saturation`）合并为一次向量写入。
6. `derived` 规则（`constant`、`power`、`shift_rgb`、`parameter_copy`）随其所属映射编码并写入。每次写入按 float32 容差回读并核对声明范围。普通失败记 WARN issue（`write_failed`、`readback_failed`、`readback_mismatch`、`readback_out_of_range`），保留其他参数与接线。锁定的 `constant` 写入仅在属性未受驱动且正常回读匹配期望值时允许继续。
7. 同一原生 CC 的链接派生参数组任一写入失败时，尝试恢复，而不是保留部分不一致的参数组。恢复把主映射还原为原始中性值，还原链接的常量/基数/位移值，并为基参数还原可写的普通映射（例如 V-Ray `advanced_gain` Gamma 失败时把 gain 还原为普通 brightness）。确认恢复成功记录 INFO 并保留 WARN 与可用接线；若恢复无法构建、写入、回读或核对范围，则报 critical `recovery_failed`，材质失败、回滚其 CC 边并阻止 SG 提交。
8. 暂存并验证目标 CC 输入：连接上游输入或复制常量 RGB，见[输入、输出、遮罩与 Alpha](#cc-io-mask-alpha)。
9. 把每个被替换源 CC 的全部下游信号插槽重定向到对应目标输出角色，再断开旧 CC 输入连接；保留的中间节点留在原位。
10. 将目标材质通道接到最终目标输出插槽。只有材质转换与着色组提交均成功后才提交材质事务，否则回滚 CC 边（见[事务](#cc-transactions)）。

<a id="cc-io-mask-alpha"></a>

## 输入、输出、遮罩与 Alpha

**源与目标输入。** CC 配置声明一个 RGB `input`。源输入查询仅查入向连接（`get_cc_input_plug`）：

- 查询异常 -> critical `input_query_failed`。
- 有上游连接 -> 目标 CC 接管该上游插槽。若上游插槽属于另一个被替换 CC，先重映射为该 CC 的目标输出角色。目标连接使用共享 `smart_connect`；失败为 critical `input_connect_failed`。
- 无上游连接 -> 读取源常量输入 RGB（含黑色与 Maya 嵌套 getAttr 形状）；读取失败为 critical `input_read_failed`。把相同 RGB 写入目标 CC 输入，回读并按 float32 容差比较；写入失败为 `input_write_failed`，回读失败/不一致为 `input_verify_failed`，均为 critical。常量从不猜测，也不跳过验证。

关键输入失败发生在改写目标接线或边之前；材质失败并回滚该材质之前的改动。

**输出角色与 Alpha。** `output` 是主 RGB 输出插槽（角色 `rgb`）。可选 `output_roles` 把 `red`、`green`、`blue`、`alpha` 映射到互不重复的分量属性（不能彼此复用或复用 `output`）。角色解析绝不根据数值推断通道：

- 主 `output` 映射到目标主 `output`（例如 `outColor` -> `resultRGB`）。
- 已配置角色映射到目标角色属性：`outColorR` -> `resultR`，存在的 `outAlpha` -> `outAlpha`。
- 精确输出插槽、嵌套分量插槽（如 `outColor.outColorR`）、共享下游边、中间节点、未选中消费者、串联 CC 输入和最终材质插槽，都在创建任何目标 CC 节点或改写任何边之前按角色解析。
- 若目标配置声明了 `output_roles` 却缺少所需角色（例如 `RedshiftColorCorrection` 或 `PxrColorCorrect` 的 alpha），转换以 `output_role_missing` 关键失败。它不会用 `outColor`、红色或其他分量替代，不创建目标 CC，保持源网络不动以便材质事务回滚。未声明 `output_roles` 的配置保持旧有同名输出属性行为和后缀推断。

当前角色边界：Maya `colorCorrect`、Arnold `aiColorCorrect`、V-Ray `VRayColorCorrection` 提供 RGB 与 alpha 角色；Redshift `RedshiftColorCorrection` 只声明 RGB 角色（无 alpha）；RenderMan `PxrColorCorrect` 只声明 `resultR` / `resultG` / `resultB`（无 alpha）。向 Redshift 或 RenderMan 转换带 alpha 角色的链会触发同一关键边界。

**输入遮罩。** 配置可声明可选标量 `input_mask`；`PxrColorCorrect` 使用 `inputMask`。当此类 CC 作为源时，遮罩必须存在、未受驱动、可读，并在 float32 容差内等于 `1.0`。有连接（受驱动）、缺失、不可读或不为 1 的遮罩在源 CC 上报 critical `unsupported_mask`，发生在创建任何目标 CC 或改写边之前；遮罩绝不近似、丢弃或复制。常量 `1.0` 遮罩为恒等，无需目标对应物（现有目标配置均未声明 `input_mask`）。

**串联与共享拓扑。** 跨多个通道共享的源 CC 只生成一个目标 CC。串联源 CC 逐链接替换：每个目标输入接收原始上游插槽或前一个目标 CC 输出角色，每个目标输出驱动下一个目标输入或原始下游目标。不复制中间节点或 CC。

<a id="cc-replacement"></a>

## 上游检测与原地替换

检测从每个已连接材质属性出发，通过 `listHistory()`（仅过去、`pdo=True`）加递归上游输入遍历搜索全部上游 CC 节点，因为 Maya history 可能遗漏工具分支。它识别任意深度、经过中间节点（`layeredTexture`、ramp、算术节点等）、串联链及共享的 CC。已生成目标 CC 与同渲染器源节点不参与替换。

任何修改前，转换器：

1. 读取并评估每个源 CC（模式、参数、问题），记录其输入与输出边。边快照包含全部信号输出对，排除 `message` 插槽及作为旧 CC 输入被废弃的目标插槽。快照查询失败为 critical `edge_snapshot_failed`。
2. 在创建或切换目标节点前验证每个所需输出角色。输出角色或源关键问题会中止，不创建目标节点，不改边。
3. 为每个源 CC 规划目标模式与参数操作。配置/模式错误为 critical；参数问题为 WARN。

随后创建目标 CC 并暂存模式、参数与目标输入。只有暂存成功后，才记录替换、把每个旧源 CC 输出边重定向到新输出角色（失败报 `edge_redirect_failed`）、断开旧 CC 输入（失败报 `input_disconnect_failed`）、解析并连接最终材质通道（`_connect_output`，失败为 critical）。旧 CC 节点、其旧输入状态和全部中间节点留在场景中；只改写该材质的被替换连接，已创建节点永不删除。失败尝试遗留的未使用目标节点不会加入批次复用缓存。

同渲染器转换（`source_renderer == target_renderer`）完全跳过 CC 替换，保持既有 CC 链不变。多个通道、材质或批次项共享的源 CC 只转换一次，并通过源到目标映射复用；批次中已生成的目标 CC 不会被重新发现为源。转换材质与未选中材质共享的节点会跟随替换，因为全部信号输出都被重定向——因此必须先保存场景。

<a id="cc-transactions"></a>

## 共享替换缓存与事务

- **缓存生命周期。** `convert_all` 开始时 `begin_batch()` 重置全部状态。每个材质调用 `begin_material()`，清空材质级问题去重、源条目缓存和事务跟踪，但保留批次的 `源 CC -> 目标 CC` 复用映射与已生成目标集合。`reset()` / 独立转换与 `end_batch()` 清空复用与问题缓存。问题在材质内按 `(源 CC 节点, 目标渲染器, 参数或开关, 原因码)` 去重；消息包含源节点、参数、原始值、尝试值和原因。失败目标 CC 从不进入复用缓存；成功的共享源 CC 由后续材质复用。
- **材质级事务。** 每个材质在转换前开启 CC 事务。回滚跟踪的改写包括下游重定向（`redirect`）、旧输入断开（`disconnect_input`）和新的源到目标映射。若材质在任一阶段失败——属性/凹凸/CC 关键错误、异常或着色组提交失败——`rollback_transaction()` 按逆序把每个被改写目标重连回原始上游插槽，重连每个已断开的旧 CC 输入，移除该材质的映射条目并丢弃已生成目标条目。之前成功的材质不受影响。回滚失败记 ERROR、写入 `ConversionResult.rollback_failures` 与 `reason`，并置 `restored = False`；存在改动、无 SG 失败且回滚确认成功时置 `restored = True`。
- **独立传输。** 没有外层材质事务时，`CCConverter.transfer()` 开启本地事务。异常时回滚并重新抛出；结果失败时回滚，把回滚失败追加到 `outcome.critical` 并标记 outcome 不为 OK。成功时提交（清除跟踪）。
- **批次与撤销。** 批次在循环前打开一个 Maya `undoInfo` chunk，并在 `finally` 中关闭，包裹全部材质；若打开失败记 WARN 并继续（无 chunk）。存在 chunk 时一次 Ctrl+Z 撤销整批。单个材质失败保持隔离；之前成功的材质保持已转换。进度回调异常记 WARN，不能中止批次。

<a id="cc-failure"></a>

## 失败分类与退化

| 结果 | 情况 | 材质 / 场景行为 |
|---|---|---|
| 成功或中性 | 受支持转换；中性参数省略 | 仅 DEBUG；无 issue |
| WARN `issues`；材质仍 `converted` 并计入 `with_issues` | 源模式未知/不可读/受驱动/无匹配/有歧义/不支持；源参数缺失/受驱动/读取失败/形状非法/非有限/越界/`writable: false`/不可写算法；目标参数 `not_mapped`、算法不匹配、range/`accepts` 守卫失败、普通写入/回读/范围失败；目标渲染器无 CC 配置旁路 `target_cc_missing`；确认的派生组恢复 | 保留其他可表示参数与可用接线。未知源模式不写源参数，但仍按 `target_modes` 创建并接线目标 CC。成功材质计入 `with_issues`；`convert_all` 记 WARN |
| Critical；材质失败并阻止新 SG 提交 | `output_role_missing`；`unsupported_mask`；`mode_configuration_failed`；`mode_switch_failed` / `mode_verify_failed`；`node_create_failed`；源/目标 `input_*` 查询/读取/写入/验证/连接失败；`edge_snapshot_failed`；`edge_redirect_failed`；`input_disconnect_failed`；最终输出连接失败；`recovery_failed`；无目标 CC 的 `bypass_connect_failed` 或 `bypass_input_missing` | 记 ERROR；在目标接线或 SG 提交前中止；该材质已改写的 CC 边回滚；回滚失败写入 `rollback_failures` 与 `reason`；已创建节点留在场景但不进缓存 |
| 无目标 CC 配置的不支持拓扑 | 目标渲染器无 CC 配置，源为间接多跳或串联链 | 非关键 `unsupported` 原因（`multi-hop CC chain through <node>` / `serial CC chain through <node>`），源网络不动，目标材质通道不接线；材质仍计入 `with_issues` |

<a id="cc-degradation"></a>

### CC 配置缺失时的退化

| 情况 | 行为 |
|---|---|
| 整个 `config/colorCorrection/` 目录缺失、含无效文件或加载校验失败 | `ConfigLoader` 记 ERROR 并拒绝整个 CC 目录：不发布部分节点索引、目标索引或参数合同。源 CC 不再被识别；通用属性传输通过 `smart_connect` 把上游插槽（直连链为源 CC 输出，间接链为中间节点输出）接到目标材质属性。源网络保持不动，不再添加 CC 专属 issue（配置错误已在加载时记录） |
| 上游 CC 节点类型不在已加载配置中 | 保留在原链中，其连接经通用属性传输通过；不添加 CC 专属转换 issue |
| 源 CC 已识别、目标渲染器无 CC 配置，直连 CC 且有上游输入连接 | 把原始上游输入插槽直接接到目标材质属性，绕过 CC；源网络不动；非关键 WARN `target_cc_missing`。若连接抛错或失败：critical `bypass_connect_failed`，材质失败 |
| 同上，直连 CC 但仅有常量输入（无上游连接） | 没有可绕过的原始输入插槽；critical `bypass_input_missing`，材质失败，目标通道不接线；常量不复制到不存在的目标 CC |
| 同上，经过中间节点的间接链或串联 CC 链 | 非关键 `unsupported` 原因；源网络不动，目标通道不接线；材质仍转换成功并带 issue |

<a id="cc-config"></a>

## 配置合同与扩展

- `config/colorCorrection/common.json` 定义通用参数名称、`type`、`neutral` 与 `combine`（即上述七个参数；只有 `contrast_pivot` 允许 `neutral: null`）。通用 hue 固定为度；逐节点原始单位用 `period` / `center` 声明。
- 每个 Maya 节点类型一个名为 `<node_type>.json` 的文件；顶层字段包括 `node_type`（必须等于文件名）、`renderer`（须在 `config/renderers.json` 注册，非原生渲染器还须有材质配置）、`plugin`、`default_target`（每渲染器恰好一个 true，须有目标模式）、`input`、`output`、可选 `output_roles`、可选 `input_mask`、`target_modes`（有序的非 unsupported 已声明模式）和 `modes`。每个模式有唯一 `id`、基于属性值且互斥的 `when` 条件、可选 `unsupported_reason` 与 `params`。
- 映射字段：`parameter`、`attribute`、`encoding`；`contrast`/`saturation`/`hue` 必有 `algorithm`；可选 `writable`（默认 true）、`range`（原始属性硬范围）、`accepts`、`derived`、`target_only`，线性对比度还有 `fixed_pivot`；`period` / `center` 仅用于 `hue_degrees`。原生类型与通用类型由中心编码表推导，映射上禁止写 `type`；未知编码或字段均为 ERROR 并拒绝整个目录。
- 编码：`identity_rgb`、`broadcast_float`、`pow2_stops`、`identity_float`、`plus_one_float`、`scale2_float`、`hue_degrees`、`uniform_rgb`、`uniform_rgb_float`、`power_contrast_rgb`、`power_contrast_float`、`hsv_hue_turns`、`hsv_saturation`。派生编码：`constant`、`power`、`shift_rgb`、`parameter_copy`。字段与校验规则见[配置参考](CONFIGURATION_zh.md#cc-node-config)；新增编码或算法仍需修改代码。
- 匹配与目标选择全部使用 JSON 数据；Python 不硬编码渲染器名称、节点类型或属性名。CC 目录校验检查结构、编码/算法、范围/守卫/派生兼容性、`node_type` 唯一性、每渲染器唯一 `default_target` 以及 `target_modes`；完整 Config Validation 还会检查插件加载状态和 Maya 属性名/类型/枚举/硬边界。

<a id="cc-related"></a>

## 相关文档

- 首页：[简体中文](../README_zh.md) · [English](../../README.md)
- 转换参考：[简体中文](CONVERSION_zh.md) · [English](CONVERSION.md)
- 配置参考（CC 节点配置）：[简体中文](CONFIGURATION_zh.md#cc-node-config) · [English](CONFIGURATION.md#cc-node-config)
- 兼容性指南：[简体中文](../guide/COMPATIBILITY_zh.md) · [English](../guide/COMPATIBILITY.md)
- 验证报告：[简体中文](../verification/COLOR_CORRECTION_zh.md) · [English](../verification/COLOR_CORRECTION.md)
