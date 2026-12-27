# 颜色校正转换验证报告

[English](COLOR_CORRECTION.md) | **简体中文**

<a id="cc-verification"></a>

## 一、范围与验收

本文记录颜色校正（Color Correction，下文简称 **CC**）转换验证的条件、方法、实测结果与适用范围，综合三组相互独立的证据：

1. **实景转换与网络级检查**（Maya 2024）：参数映射、实际属性回读、原地替换、共享/串联拓扑、问题上报与跨阶段失败传递。这些检查未执行渲染，不代表最终画面或像素一致。
2. **三端色卡与合成板**（Maya 2024）：相对 Redshift 2027.1.0 `updated` 模式的线性 RGB 渲染对照，用于设定并限定可测量的颜色映射验收标准。
3. **24 色块六方向交叉验证实验**（Maya 2027、RenderMan 28.0）：24 块合成 ACEScg 色卡在 RenderMan、Arnold、Redshift `updated` 与 V-Ray 四者之间的全部六个两两方向对比。

验收标准：

- 实景验证只检查参数、回读、网络、着色组（SG）接线和问题；不验收画面外观。
- 三端色卡与 24 色块六方向交叉验证实验使用**线性 RGB 逐通道绝对误差 ≤ 0.05（含 0.05）**，按未舍入数值判断。六方向实验对每条映射取 72 个未舍入线性 RGB 色块通道均值的最大绝对误差（24 色块 × 3 通道），不裁剪、不扣除旁路误差。
- 颜色映射阈值只适用于已测映射组合，不放宽节点接线检查，也不是渲染器的一般范围限制。
- 标注 **实测** 的内容来自已记录的渲染、属性回读、写入调用记录或真实 Maya 检查。标注 **推断** 或 **未验证** 的内容是行为解释、外推或尚未验证的方案，不作为验收证据。

<a id="cc-methods"></a>

## 二、实验条件与方法

<a id="cc-methods-live"></a>

### 2.1 实景转换

- 历史轮次：2026-12-17，Maya 2024。
- 最新复验：2026-12-19，基准提交 `343894c`。环境：Maya 2024、Python 3.10.8、MtoA 5.5.6.2、Redshift 2027.1.0、V-Ray 7.40.02、lookdevKit 1.0，OCIO 使用 `ACEScg`。
- 客户场景只读打开。仅转换 `RedshiftMaterial`，排除 8 个 `RedshiftStandardMaterial`。场景包含 203 个材质和 53 个源 CC；最新复验中 49 个 CC 参与转换，其余 4 个仅服务被排除材质并保持不变。
- 原场景及引用文件从未保存或修改。历史轮次中原文件与 10 个引用文件的哈希在转换前后保持一致；最新复验中原场景及全部引用文件的哈希同样在转换前后保持一致。
- 两个目标分别在独立进程中从原始场景开始；Arnold 与 V-Ray 均不保存场景、不修改引用文件、未执行渲染。
- 共享 CC、串联 CC 和常量输入等 CC 原地替换用例在独立合成的真实 Maya 场景中验证。跨阶段失败传递使用 6 个主用例和 8 个补充用例；检查记录实际写入调用，而不是只依据目标属性默认值。`read_failed` 与 `missing_attribute` 使用局部故障注入，其余主用例使用真实 Maya 节点与属性。

<a id="cc-methods-chart"></a>

### 2.2 三端色卡与合成板

- **三端色卡：** 24 个 ACEScg ColorChecker 2014 色块与 Redshift 2027.1.0 `updated` 模式对比。对每个色块取中心区域平均线性 EXR RGB，计算对 Redshift 的 72 个通道差值中最大的绝对值，与含端点的 **0.05** 阈值比较，按未舍入数值判断。目标直通误差与 Redshift 默认 CC 相对直通的偏差单独测量，未扣除基线。
- **合成板：** 另外 30 个输入，包括 23 个常规 0–1 样本、5 个 HDR 样本和 2 个含负分量样本。对比度行采用重新拟合的直线（中心 0.5、斜率约 0.784）；其余行与色卡测试采用相同候选组合。
- **亮度参考：** 每个目标通过 4 组增益参考。合成参考场景为 64×64 全帧平面；仅 Arnold 合成参考场景断开默认 `defaultArnoldRenderOptions.imagers` 连接以关闭默认降噪/后处理，V-Ray 合成场景不变；运行要求输出写入新建空目录。
- **实景预览**是单独的渲染输出管线检查。转换后的场景只含 Redshift 灯光（未转换），源场景提示缺失外部贴图：Arnold 预览出现洋红轮廓、V-Ray 接近全黑。两者均不能用于外观、灯光或像素验收。

<a id="cc-methods-renderman"></a>

### 2.3 24 色块六方向交叉验证实验

参考实验使用 Maya 2027、RenderMan 28.0 / RfM 28.0（`2437931`）、Arnold 7.5.4.0 / MtoA 5.6.4、Redshift 2027.1.0 与 V-Ray 7（`vrayformaya`）。RenderMan 渲染在本地非商业（NCR）合成研究许可下运行。实验围绕 RenderMan 比较 24 块合成 ACEScg 色卡的全部六个方向（RenderMan ↔ Arnold、RenderMan ↔ Redshift `updated`、RenderMan ↔ V-Ray），共 42 条链接。每条链接只变化一个参数族。RenderMan 的 CC 节点没有 alpha 输出；因此独立 alpha 明确不支持并被拒绝，未测试。

评分与单元质量（实测）：

- 评分依据：Maya 2027 真实渲染抽取的 24 色块单元，每条链接取 72 个未舍入的场景线性 ACEScg 色块通道均值；未用模型预测替代实测单元。
- 评分：72 个值中的最大逐通道绝对误差；阈值 **0.05（含）**；不裁剪、不扣除旁路误差。
- 单元有效性控制：直通相对色卡、中性相对直通的残差都远低于阈值；全部数值有限。

| 来源侧 | 版本 | 分辨率 | 直通相对色卡 MaxAE | 中性相对直通 MaxAE | 最大标准差 |
|---|---|---|---:|---:|---:|
| RenderMan | RenderMan 28.0 / RfM 28.0 @ 2437931 | 256×2080 | 0.00011719 | 4.47×10⁻⁸ | 1.48×10⁻⁷ |
| Arnold | Arnold 7.5.4.0 / MtoA 5.6.4 | 768×480 | 4.19×10⁻⁸ | 9.97×10⁻⁹ | 6.25×10⁻⁸ |
| Redshift | Redshift 2027.1.0 | 256×1120 | 0.00013043 | 3.29×10⁻¹⁰ | 1.72×10⁻⁸ |
| V-Ray | V-Ray 7（`vrayformaya`） | 768×640 | 1.61×10⁻⁸ | 1.21×10⁻⁷ | 6.42×10⁻⁸ |

RenderMan 约 0.000117 的直通残差来自实验中的半浮点贴图转换，仍远低于 0.05 阈值。

更早的一次探索性交叉色卡渲染被拒绝且未用做测量：Arnold（512×640）与 Redshift（256×1120）渲染在空间上错位，因为 Arnold 将逻辑 `orthographicWidth` 经过胶片孔径投影（缩放/裁切），而 Redshift 把 `orthographicWidth` 映射为正交高度。错位单元的直通相对色卡误差最高约为 Arnold 0.42、Redshift 0.61，最大标准差最高约 0.34。适配器随后修正（Arnold 使用水平 film fit `filmFit=1`；Redshift 用像素高宽比缩放 `orthographicWidth`，使正交高度等于色卡高度），并以全新构建与渲染产生本文报告的全部单元。

<a id="cc-live-verification"></a>

## 三、实景与网络验证结果

<a id="cc-live-verification-historical"></a>

### 3.1 历史实景复验（2026-12-17）

两个目标分别从原始场景开始，原文件与 10 个引用文件的哈希均未改变。仅测试 `RedshiftMaterial`，排除 8 个 `RedshiftStandardMaterial`。**实测：**

| 检查项 | Arnold `aiOpenPBRSurface` | V-Ray `VRayMtl` |
|---|---:|---:|
| 材质和 SG 接线成功 | 203/203 | 203/203 |
| CC 有效倍率回读正确 | 49/49 | 49/49 |
| 转换失败 | 0 | 0 |
| 有提示/issues 的材质 | 46 | 41 |

共识别 53 个源 CC，49 个参与本轮转换。Arnold 原有 49 个倍率误映射、V-Ray 原有 37 个亮度越界问题均已解决。这里验证的是参数和连接，不能据此判断整张画面一致。

本轮当时有 38 个材质涉及暂不转换的参数：36 个饱和度、1 个对比度、1 个 Gamma；这些新映射在该轮尚未完成实景复验，2026-12-19 的最新复验见 3.2。

工具在内存中开启部分共享 `file` 节点的 Alpha Is Luminance：Arnold 涉及 9 个节点、8 个材质，V-Ray 涉及 3 个节点、3 个材质。共享这些贴图的其他连接也可能受影响。

每个目标的 4 组增益参考均通过；合成参考与预览条件见 2.2。全场景预览中 Arnold 出现洋红轮廓、V-Ray 接近全黑，未通过外观验收；预览只检查渲染输出管线。

<a id="cc-live-verification-current"></a>

### 3.2 最新实景复验（2026-12-19）

基准提交 `343894c`，环境见 2.1。仅转换 `RedshiftMaterial`，排除 8 个 `RedshiftStandardMaterial`；Arnold 与 V-Ray 分别在独立进程中从原始场景转换，不保存场景、不修改引用文件、未执行渲染。原场景及全部引用文件的哈希在转换前后保持一致。**实测：**

| 检查项 | Arnold 历史 | Arnold 当前 | V-Ray 历史 | V-Ray 当前 |
|---|---:|---:|---:|---:|
| 转换成功 | 203/203 | 203/203 | 203/203 | 203/203 |
| CC 有效倍率验证 | 49/49 | 49/49 | 49/49 | 49/49 |
| 转换失败 | 0 | 0 | 0 | 0 |
| 有 issues 的材质 | 46 | 1 | 41 | 37 |

当前转换耗时（仅材质转换阶段）：Arnold 约 **2.24 秒**，V-Ray 约 **2.27 秒**；不包含 Maya 启动、场景加载及完整诊断耗时，不作为固定性能承诺。

- 两端均完成 203 个材质及其 SG 接线。共识别 53 个源 CC，其中 49 个参与转换，另外 4 个仅服务被排除材质并保持不动。
- Arnold 原有倍率误映射问题未复现；V-Ray 原有 37 个 Brightness 越界问题未复现。
- Arnold 的 36 个 `Saturation=0.7` 均正确映射；`Gamma=1.5 / Level=1.25` 组合在 Arnold 与 V-Ray 均正确映射，V-Ray Gamma 派生参数组实际回读符合预期。
- 两端均保留 1 个非中性 Contrast 的 `not_writable` 提示；V-Ray 另有 36 个 Saturation 的 `unsupported_algorithm` 提示。V-Ray 当前 37 个问题由上述两类组成，与历史上的 37 个 Brightness 越界问题原因不同。剩余提示均属于当前正式配置定义的预期降级。

<a id="cc-replacement-verification"></a>

### 3.3 CC 原地替换与跨阶段失败传递

**CC 原地替换（在真实 Maya 合成场景与实景中实测）。** 转换保留旧 CC 节点；目标 CC 正确接管上游输入并重定向下游连接；`layeredTexture` 中间节点原位保留、不复制；每个目标实际参与转换的 `outColorR` 分量路径为 1 条并正确转换，场景中另一条 `outColorR` 路径仅属于被排除材质且保持不变；未增加 CC 补偿节点或辅助节点。共享 CC、串联 CC 和常量输入在独立合成的真实 Maya 场景中验证；实景中每个目标只有一条实际参与转换的分量路径。

**跨阶段失败传递（实测）。** 6 个主用例与 8 个补充用例验证：

- Contrast 为中性值时允许 Gamma 正常写入。
- 非中性且不可写的 Contrast、受真实上游节点驱动的 Contrast、读取失败、属性缺失，以及超范围 Saturation，均能正确阻止依赖它们的 Gamma 写入。
- 验证记录实际写入调用，不仅依据目标属性默认值判断。
- 有效 Gain 及接线保留；源参数失败与目标依赖失败分别报告；不影响同批次其他材质或候选目标模式。
- `read_failed` 与 `missing_attribute` 为局部故障注入，其余主用例使用真实 Maya 节点与属性。

**适用范围。** 最新验证覆盖参数映射、实际属性回读、节点网络、SG 接线和问题上报；未执行实际渲染，不代表最终画面或像素一致。客户场景没有置换连接，不能据此宣称完成实景置换转换验证。历史与当前的问题计数原因不同，不能作为同一缺陷直接比较。

<a id="cc-results"></a>

## 四、三端色卡与合成板结果

<a id="cc-chart-errors"></a>

### 4.1 验收标准与色卡误差

**验收标准为线性 RGB 逐通道绝对误差不超过 0.05（含 0.05）。** 下表列出每个候选对 Redshift 2027.1.0 `updated` 模式的 72 个通道差值中最大的绝对值，按未舍入数值判断。**实测：**

| Redshift 输入 | Arnold 候选与最大误差 | V-Ray 候选与最大误差 |
|---|---|---|
| 饱和度 0.7、Level 2 | Saturation 0.7、Multiply 2，**0.00580 通过** | Advanced Gain 2、Saturation −0.3，**0.18616 超差** |
| 对比度 0.1 | Contrast 0.2、中心 0.5，**0.21662 超差** | Standard Contrast 0.2，**0.21662 超差** |
| Gamma 1.5、Level 1.25 | Gamma 1.5、Multiply 1.25，**0.00316 通过** | Advanced Contrast 1.5、Base 1、Gain = 1.25^1.5，**0.00316 通过** |

其他实测基线：两端目标直通误差均小于 0.00005。Redshift 默认 CC 相对直通偏差最高约 0.00293；表中未扣除它。V-Ray 只写 1.25 倍亮度、跳过 Gamma 时误差约 0.18556。

<a id="cc-chart-differences"></a>

### 4.2 差异来源

**实测像素行为：** 输入 (0.125, 0.25, 0.75) 完全去饱和时，Redshift `updated` 与 Arnold 输出约 0.75 灰，V-Ray 的中点饱和度算法输出 0.4375 灰。Redshift 对比度 0.1 保持黑白端点，却把 0.25 灰提升到约 0.45。

**推断解释：** 固定斜率的直线无法同时满足黑白端点与该中间调条件。上述实测误差表与不同的饱和度 pivot、对比度曲线一致。

**由样本推断的渲染器行为（不是厂商源码结论）：** 在本轮样本中，Redshift `updated` 先取输入绝对值，再做 Gamma 或饱和度调整，最后乘 Level；单项 Gamma 组合符合 `Level × |x|^(1/Gamma)`。Arnold 的 Gamma 在倍率之前。V-Ray 用 Advanced Contrast 与 Base 1 表达同一路径，并把 V-Ray Gain 写为 `Level**Gamma`。Arnold 与 V-Ray 的负值处理不同。V-Ray Gamma 占用 Advanced Contrast，因此同一节点不能再同时表达另一项对比度操作；也不启用无关的幂对比度写入。

<a id="cc-synthetic-board"></a>

### 4.3 合成板输入与范围依据

合成板另外测试 30 个输入。下表为最大通道绝对误差；对比度行采用重新拟合的直线（中心 0.5、斜率约 0.784），其余行与色卡测试采用相同组合。**实测：**

| 候选 | 常规 0–1（23 个） | HDR（5 个） | 含负分量（2 个） |
|---|---:|---:|---:|
| Arnold 饱和度 | 0.00053 | 0.00075 | 0.56016 |
| V-Ray 饱和度 | 0.30016 | 1.05000 | 0.64016 |
| Arnold / V-Ray 线性对比度 | 0.16896 | 2.81790 | 0.47716 / 0.32047 |
| Arnold Gamma | 0.00043 | 0.00076 | 0.67751 |
| V-Ray Gamma | 0.00043 | 0.00076 | 0.42751 |

**配置范围的依据：** Arnold 饱和度 1.5 在常规色块上最大误差达 0.30，因此只启用 `S ∈ [0, 1]` 的降饱和度。V-Ray 饱和度和两端对比度继续报告提示。含负分量时默认 CC 就可能改变颜色，且各渲染器对负值处理不同；未知贴图像素按非负假设处理，不扫描图像。

<a id="cc-saturation-directions"></a>

### 4.4 饱和度方向边界：实测与推断

正式转换器有意跳过 Redshift `updated` 与 Arnold 两个源方向向 V-Ray 写入非中性饱和度，保留其他可表示参数并记录 WARN issue。这两个方向的证据等级不同，不能混为一谈：

- **实测（Redshift `updated` → V-Ray，渲染色卡）：** Redshift `updated` 以 RGB 最大值为去饱和参考，V-Ray Standard 与 Advanced 取最大值和最小值的中点。亮度差随像素变化，用固定偏移补偿会抬高灰阶。`Saturation = 0.7`、`Level = 2` 时，直接写 `S − 1` 的色卡 MaxAE 约为 **0.1862**（表中值 0.18616）；已测单节点联合拟合方案中最低仍约为 **0.1535**。两者均超过线性 RGB 验收阈值 0.05。
- **仅推断与离线规划（Arnold → V-Ray，未做色卡渲染）：** Arnold 与 Redshift `updated` 的饱和度映射均声明为 `hsv_scale`，据此推断直接换算到 V-Ray 同样会产生随像素变化的亮度偏差。离线规划已确认 `Saturation = 0.7` 时，V-Ray `standard` 报 `algorithm_mismatch`，`advanced_gain` 报 `unsupported_algorithm`，两者都跳过写入。此方向没有色卡对照渲染；上面的 Redshift → V-Ray 数值是 Redshift 的实测结果，不能引用为 Arnold 实测值。

<a id="cc-contrast-future"></a>

### 4.5 对比度后续方案（推断，未验证）

若允许辅助节点，可再测试分段曲线。对 0–1 输入 `x`、对比度 `c`，取 `t = 2 × min(x, 1 − x)`，计算 `z = 0.5 × t / (t + c / (1 − c) × (1 − t))`；`x ≤ 0.5` 时输出 `z`，否则输出 `1 − z`。`c = 0.1`、`0.25`、`0.75` 时，84 个灰阶样本的离线拟合误差不超过 **0.00054**。

这只是离线数学拟合。辅助节点实现尚未验证，不能直接外推到 HDR 或端点参数，也未实现：当前转换器不插入辅助节点。**未验证方案，不是已测渲染器证据。**

<a id="cc-renderman-cross"></a>

## 五、24 色块六方向交叉验证结果

### 5.1 实验使用的转换规则

参考实验每条链接只测试一个参数族；需要标量转换时使用各分量相等的 RGB 控件。**实验规则（映射定义，不是转换器保证）：**

| 参数 | 测试的跨渲染规则 |
|---|---|
| `gain` | RenderMan `rgbGain = [g, g, g]` ↔ Arnold `multiply = [g, g, g]` ↔ Redshift `updated` `level = g` ↔ V-Ray `adv_brightness = g`（gain 模式） |
| `exposure` | RenderMan `exposure = e` ↔ Arnold `exposure = e` ↔ V-Ray `adv_exposure_mode=1` F-Stops `adv_brightness = e`；Redshift `updated` 不可表示 |
| `offset` | RenderMan `outputMin = [o, o, o]` / `outputMax = [1+o, 1+o, 1+o]` ↔ Arnold `add = [o, o, o]` ↔ V-Ray `adv_offset = o`；Redshift `updated` 不可表示 |
| `gamma` | RenderMan gamma `g` ↔ Arnold `gamma = g` ↔ Redshift `updated` `gamma = g`；V-Ray `adv_contrast = g`、`adv_base = 1`（输出 `x^(1/g)`） |
| `contrast`（RenderMan ↔ V-Ray） | RenderMan 幂曲线：`C = min(clamp(contrast, -1, 1) × 0.5 + 0.5, 0.999)`，`P = log(1 − C) / F_LOGDOTFIVE`，`F_LOGDOTFIVE = -0.30102999566`；RenderMan → V-Ray：`adv_contrast = 1/P`、`adv_base = contrastPivot`；V-Ray → RenderMan：`P = 1/adv_contrast`、`C = 1 − exp(P × F_LOGDOTFIVE)`、`contrast = 2C − 1`、`contrastPivot = adv_base`。范围：输入与 pivot/base 均为正；未映射带负输入/带符号 pivot 的差异 |
| `contrast_pivot` | RenderMan `contrastPivot = [p, p, p]` ↔ V-Ray `adv_base = p`；RenderMan ↔ Arnold 与 RenderMan ↔ Redshift 的对比度/pivot 为被拒绝的负向对照 |
| `saturation` | RenderMan `hsv[1] = s` ↔ Arnold `saturation = s` ↔ Redshift `updated` `saturation = s`；对 V-Ray 中点 pivot 被拒绝 |
| `hue` | RenderMan `hsv[0]` 圈 ↔ Arnold `hueShift` 圈 ↔ Redshift `hue` 度 ↔ V-Ray `hue_shift` 度（`度 = 360 × 圈`） |

### 5.2 方向矩阵与实测误差

**实测汇总：** 六个方向共 42 条链接；**34 条映射链接通过**，**8 条拒绝链接失败**，**0 条意外结果**。通过项的最大误差为 **0.000737**（RenderMan → V-Ray `contrast_pivot`，0.00073665）。全部通过映射的 MaxAE ≤0.000737，远低于 0.05。被拒绝链接是真实测量得到的负向对照，不是缺失数据。

下表为**实测 MaxAE**（72 个未舍入通道差值中的最大者）。✓ = ≤0.05 通过；✗ = 拒绝（>0.05）；— = 该对未测试该链接或该参数不可表示。

| 参数 | RM → Arnold | Arnold → RM | RM → Redshift | Redshift → RM | RM → V-Ray | V-Ray → RM |
|---|---:|---:|---:|---:|---:|---:|
| `gain` | 0.000176 ✓ | 0.000176 ✓ | 0.000277 ✓ | 0.000277 ✓ | 0.000176 ✓ | 0.000176 ✓ |
| `offset` | 0.000117 ✓ | 0.000117 ✓ | — | — | 0.000117 ✓ | 0.000117 ✓ |
| `gamma` | 0.0000951 ✓ | 0.0000951 ✓ | 0.000210 ✓ | 0.000210 ✓ | 0.0000951 ✓ | 0.0000951 ✓ |
| `contrast` | 0.500000 ✗ | 0.500000 ✗ | 0.684328 ✗ | 0.684328 ✗ | 0.00020182 ✓ | 0.00006774 ✓ |
| `contrast_pivot` | 0.500000 ✗ | 0.500000 ✗ | — | — | 0.00073665 ✓ | 0.00006894 ✓ |
| `saturation` | 0.000117 ✓ | 0.000117 ✓ | 0.00014449 ✓ | 0.00014449 ✓ | 0.098738 ✗ | 0.098738 ✗ |
| `hue` | 0.00023904 ✓ | 0.00023904 ✓ | 0.00007904 ✓ | 0.00007904 ✓ | 0.00023895 ✓ | 0.00023895 ✓ |
| `exposure` | 0.00023437 ✓ | 0.00023437 ✓ | — | — | 0.00023443 ✓ | 0.00023443 ✓ |

Redshift `updated` 的对比度 pivot 固定为 0.5，因此 RenderMan ↔ Redshift 未单独测试 pivot 链接；上表对比度链接被拒绝。矩阵中可见的方向差异：RenderMan ↔ V-Ray 的对比度与 pivot 双向通过但残差不同（对比度 0.00020182 / 0.00006774；pivot 0.00073665 / 0.00006894），其余通过项残差对称。

<a id="cc-renderman-rejected"></a>

### 5.3 被拒绝的负向对照与原因

| 对比方向与参数 | 链接数 | 实测 MaxAE | 原因 |
|---|---:|---:|---|
| RenderMan ↔ Arnold `contrast` 与 `contrast_pivot` | 4（双向、两个参数） | 各 0.500000 | `algorithm_mismatch`：`PxrColorCorrect` 使用围绕 `contrastPivot` 的逐通道幂曲线；`aiColorCorrect` 使用围绕 `contrastPivot` 的线性对比度 |
| RenderMan ↔ Redshift `updated` `contrast` | 2 | 0.684328 | `algorithm_mismatch`：幂对比度相对 Redshift `updated` 对比度曲线 |
| RenderMan ↔ V-Ray `saturation` | 2 | 0.098738 | `algorithm_mismatch`：RenderMan HSV 饱和度以 V=max 为 pivot；V-Ray 饱和度使用中点 pivot |

全部 8 条被拒绝链接都是实测失败且符合预期，它们作为对照界定了映射保证的边界。

<a id="cc-renderman-scope"></a>

### 5.4 不支持、范围外与未测情况

| 来源 / 目标 | 参数 | 状态 | 原因 / 范围 |
|---|---|---|---|
| Redshift ↔ RenderMan | `exposure`、`offset` | 不可表示 | Redshift `updated` 没有曝光档位或加性 offset 参数（增益/level 可表示 2 倍档位） |
| 任意 | 旧 Redshift 模式 | 范围外 | 本实验仅覆盖 `updatedMode=true`、`xsiMode=false`，未覆盖传统模式、`default` 或 `XSI` |
| 任意 | 其他 V-Ray 模式 | 范围外 | 只映射 V-Ray `lightness_mode=1` 的 advanced gain/F-Stop 模式 |
| RenderMan → 任意 | 逐通道 gain | 未测 | 交叉渲染只使用消色差标量 gain；逐通道向量 gain 只在 RenderMan 上单独验证 |
| 任意 ↔ 任意 | 负值、HDR 或极端输入 | 未测 | 跨渲染评分只使用非负 24 色块合成色卡；负值/HDR/极端输入只在 RenderMan 上单独验证 |
| 任意 ↔ 任意 | 多参数交互 | 未测 | 每个交叉用例只变化一个参数族；不声称同时多阶段组合等价 |
| 任意 → RenderMan | 独立 alpha | 不支持 | `PxrColorCorrect` 没有 alpha 通道/端口；alpha 能力在注册表/模型中为 false，公开 predict 路径会拒绝 |

参考实验只证明各单项控制在合成色卡上的已测行为，不能证明任意参数组合、带符号输入、遮罩或独立 alpha 等价。正式转换器的守卫可以比参考表更窄：例如在 `hsv_scale` 目标上饱和度只对 `S ∈ [0, 1]` 写入，Gamma 组合只限于已测取值，若干目标映射保持 `writable: false`（见[颜色校正转换规格](../reference/COLOR_CORRECTION_zh.md#cc-guards)）。

<a id="cc-limits"></a>

## 六、误差限制、适用范围与不支持的结论

### 6.1 实测与推断/未验证的区分

| 类型 | 项目 |
|---|---|
| 实测 | 实景计数、回读、问题数、哈希与耗时；真实 Maya 中的原地替换与失败传递行为；色卡与合成板 MaxAE 及直通基线；Redshift `updated` → V-Ray 饱和度 `S=0.7` / `Level=2` 直接换算 MaxAE 约 0.1862 与单节点拟合最低约 0.1535；24 色块六方向 42 条链接矩阵、被拒绝对照、单元残差与初始错位色卡的校准拒绝；亮度参考通过组数 |
| 由实测样本或离线规划推断 | Redshift `updated` 的绝对值/Gamma/饱和度/Level 顺序与 `Level × |x|^(1/Gamma)` 行为；Arnold Gamma 在倍率之前的顺序；V-Ray Advanced Contrast/Base 1 表示与 `Level**Gamma` 增益；由实测 pivot/曲线差异解释线性对比度和饱和度的失败；负值处理差异；Arnold → V-Ray 饱和度跳过仅基于算法推断与离线规划，未做色卡渲染 |
| 未验证或未测 | 辅助节点分段对比度曲线（仅离线拟合，未实现）；任意多参数组合；跨渲染逐通道 gain；跨渲染负值/HDR/极端输入；参考渲染中的遮罩或独立 alpha 等价；实景转换的完整外观或像素等价 |

### 6.2 适用范围与限制

- **实景：** 仅覆盖参数映射、实际属性回读、节点网络、SG 接线和问题上报；未渲染，因此不代表最终画面或像素一致。客户场景没有置换连接，不能据此宣称完成实景置换转换验证。2026-12-17 历史轮次执行时新 CC 映射尚未全部完成；2026-12-19 复验验证的是基准 `343894c` 时的配置。历史与当前的问题计数原因不同。
- **三端色卡：** 验收只适用于已测的 Redshift 2027.1.0 `updated` 映射组合，不是渲染器的一般范围限制，也不重新解释或覆盖其他验证结果。含负分量的输入不在映射保证范围内；未知贴图像素按非负假设处理，不读取或扫描图像。超出已测 Gamma/Level 组合的输入及非中性对比度仍只报告。不插入辅助节点。
- **24 色块六方向交叉验证实验：** 评分是在 24 块非负合成 ACEScg 色卡上对单项控制做参考渲染测得，不是对任意材质做端到端转换器渲染。它们不能证明任意组合、带符号输入、遮罩或独立 alpha。正式转换器可能因配置守卫更窄而拒绝参考控制通过的值。RenderMan 渲染使用本地非商业（NCR）合成研究许可。
- **预览渲染：** 只检查渲染输出管线，不能用于外观、灯光或像素验收（Arnold 洋红轮廓、V-Ray 接近全黑）。
- **网络改写：** 跨渲染器原地 CC 替换会改写原网络并影响共享该 CC 的未选中材质。转换前保存场景；失败材质会回滚其 CC 边改写并报告回滚失败，同批次之前成功的材质保持已转换。

<a id="cc-related"></a>

## 七、相关文档

- 首页：[简体中文](../README_zh.md) · [English](../../README.md)
- 颜色校正转换规格：[简体中文](../reference/COLOR_CORRECTION_zh.md) · [English](../reference/COLOR_CORRECTION.md)
- 转换参考：[简体中文](../reference/CONVERSION_zh.md) · [English](../reference/CONVERSION.md)
- 配置参考：[简体中文](../reference/CONFIGURATION_zh.md) · [English](../reference/CONFIGURATION.md)
- 兼容性指南：[简体中文](../guide/COMPATIBILITY_zh.md) · [English](../guide/COMPATIBILITY.md)
