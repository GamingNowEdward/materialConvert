# 已知限制与转换损失

[返回首页](README_zh.md) · [English](KNOWN_LIMITATIONS.md) · [完整兼容性表](guide/COMPATIBILITY_zh.md)

> [!WARNING]
> **跨渲染器转换前先保存场景。** 如果两个材质共用颜色校正（CC）节点，转换其中一个会把另一个也接到替换后的 CC。只选中一个材质不能隔离影响。需要独立调整时，请先拆分共享网络。

先选**源材质**，再在表中查找**目标材质**。箭头只表示单向转换。只列已知风险；未列出的方向仍需试渲。本文依据仓库内的材质/CC/凹凸配置、实际转换代码与现有测试及验证文档整理，没有重新执行渲染；配置支持不代表任意网络或像素等价。

**告警图例**

- **是**：满足触发条件时逐材质记录 Log → WARN 并写入材质 `issues`；材质仍 `converted=True`，批次计入 `with_issues` 并在批次汇总 WARN。
- **批次 INFO**：已声明的限制未启用时只记 INFO，不计入 `issues`；同一批次内相同提示文本只记一次，独立转换每次记 INFO。
- **部分**：只有部分可检测步骤会告警，其余情况需要手动复核。
- **否**：没有自动告警，需要手动复核。
- **关键失败**：记 ERROR，材质 `converted=False`，不提交着色组接线并回滚该材质已改写的 CC 边；已创建的新节点保留在场景中。
- **已声明限制的启用条件**：源 `active_when` 权重有连接、值非 0 或不可读，或任一丢失控件有连接；未启用时只记批次 INFO。SSS 与 Fuzz 限制均适用此规则。

**损失类型**

- **确定丢失**：目标无法表达该源值或连接（跳过、使用默认值、置黑或断开等）。
- **近似**：转换器写入公式、统计量或推断值，外观不保证，必须复核渲染。
- **条件保留**：满足触发条件时精确保留；其他情况按行内说明降级或告警。
- **需手动检查**：转换器不转换、只提示或没有告警，需要在目标材质或上游网络中手动核对/重建。

**源材质**：[aiStandardSurface](#aistandardsurface) · [aiOpenPBRSurface](#aiopenpbrsurface) · [RedshiftMaterial](#redshiftmaterial) · [RedshiftStandardMaterial](#redshiftstandardmaterial) · [RedshiftOpenPBRMaterial](#redshiftopenpbrmaterial) · [VRayMtl](#vraymtl) · [PxrSurface](#pxrsurface)

**源校色节点**：[aiColorCorrect](#aicolorcorrect) · [RedshiftColorCorrection](#redshiftcolorcorrection) · [VRayColorCorrection](#vraycolorcorrection) · [PxrColorCorrect](#pxrcolorcorrect) · [colorCorrect](#colorcorrect)

[通道覆盖](#channels) · [次表面散射（SSS）](#sss) · [自发光](#emission-details) · [法线与凹凸](#normals) · [置换](#displacement) · [通用限制](#general)

## 一、材质转换

发光单位倍率按目标除数 ÷ 源除数计算。Arnold OpenPBR 默认 1000；Redshift OpenPBR 开启单位时为 683、关闭时为 1000；其余材质为 1。节点缺失时使用已验证默认值；已有设置节点读取失败、属性缺失或值非法时，跳过该材质的发光写入并记 WARN 与 `issues`。

<a id="channels"></a>
### 通道覆盖与明确不支持

下表汇总 `config/material/common.json` 中全部通道的转换范围，便于先判断哪些通道会被转换、哪些需要手动处理。逐方向的触发条件见各材质表与后续专节。

| 通道 | 覆盖情况 | 主要限制与告警 | 详见 |
|---|---|---|---|
| 基础/漫反射（`baseColor`、`baseColorWeight`、`roughness`） | 7 种材质均直接映射 | 源颜色为静态纯黑且对应权重静态大于 0 时，先把源侧权重视为 0（仅 INFO，不告警）；`PxrSurface` 的基色/权重由金属度联合模型接管 | 金属度与反射、通用限制 |
| 高光（`specularWeight`、`specularColor`、`specularRoughness`、`specularAnisotropy`、`ior`） | 除 `PxrSurface` 缺 `specularWeight`/`specularColor` 外均直接映射 | 转入 `PxrSurface` 时非中性/有连接值记 `no target mapping` WARN（`specularWeight=1`、`specularColor=(1,1,1)` 静态值除外）；**转出 `PxrSurface` 时目标使用默认值且无告警**；V-Ray 源 `useRoughness=0` 时 `specularRoughness` 条件反转；各向异性负值写无符号目标失败 WARN，`rotation` 不转换且无告警；IOR 只直接传值，不做物理折射换算 | 各材质表、通用限制 |
| 金属度（`metallic`） | 6 种材质直接映射；`PxrSurface` 无直接属性，使用联合模型近似/反推 | 转入 `PxrSurface`：常量/贴图金属度近似逐材质 WARN；转出 `PxrSurface`：模板/数值/贴图检查拒绝则跳过推断，成功也会 WARN 退化或不可唯一验证；`RedshiftMaterial` 金属度前置条件失败为关键失败 | 金属度与反射 |
| 透射/折射（`transmissionWeight`、`transmissionColor`、`thinWalled`） | 7 种材质均映射 | 不做物理玻璃模型转换；涉及 `PxrSurface` 的联合路径对非中性/有连接的 `transmissionWeight` 额外 WARN（玻璃反射与折射控制不等价）；`thinWalled` 是薄壁开关，**不是 Thin Film** | 各材质表、Thin Film 行 |
| 次表面散射（`subsurfaceWeight`、`subsurfaceColor`、`subsurfaceRadius`、`subsurfaceScale`） | 5 种材质完整映射；`VRayMtl` 缺半径/缩放，`PxrSurface` 缺 MFP/半径/缩放 | 见 [次表面散射（SSS）](#sss)；V-Ray 目标 `translucencyMode=6` 前置条件失败为关键失败；V-Ray Legacy SSS 不迁移且无告警；`PxrSurface` 与 `VRayMtl` 双方均缺半径/缩放时无任何限制提示 | SSS 专节 |
| 清漆（`coatWeight`、`coatColor`、`coatRoughness`、`coatIor`） | `PxrSurface` 仅映射 `coatRoughness→clearcoatRoughness`，其余 6 种完整映射 | 转入 `PxrSurface` 时其余清漆控件非中性/有连接记 `no target mapping` WARN（`coatWeight` 无连接且为 0 时的 `coatColor`/`coatIor` 不报）；**转出 `PxrSurface` 时目标使用默认值且无告警**；V-Ray 源 `useRoughness=0` 时 `coatRoughness` 条件反转 | 各材质表、通用限制 |
| 绒毛/Sheen（`fuzzWeight`、`fuzzColor`、`fuzzRoughness`） | 除 `PxrSurface` 缺 `fuzzRoughness` 外均映射 | `PxrSurface` 声明限制 `Cone angle and roughness are not interchangeable.`：启用时逐材质 WARN，未启用时批次 INFO；V-Ray 源 `useRoughness=0` 时 `fuzzRoughness` 条件反转 | 各材质表、通用限制 |
| 自发光（`emissionWeight`、`emissionColor`） | 全部有表示；`VRayMtl` 为折叠颜色 `illumColor`，无独立权重 | OpenPBR 发光除数 1000/683/1000 只换算常量；动态权重无法乘倍率时保留连接并 WARN；`RedshiftMaterial` 目标权重连接可能被渲染器忽略；V-Ray 折叠与 `PxrSurface→VRayMtl` 按表降级 | 自发光 |
| 不透明度（`opacity`） | 7 种材质均映射（`PxrSurface→presence`） | 联合路径对非中性/有连接 `opacity` 额外 WARN（镂空 `presence` 与 RGB 不透明度可能不同）；颜色写入标量目标失败时回退首通道只记 INFO；不参与 Alpha Is Luminance 扫描 | 各材质表、通用限制 |
| Thin Film（薄膜干涉/iridescence） | **不在支持范围**：通用属性与所有材质 JSON 均无 Thin Film 映射 | 不采集、不转换、不产生告警；源材质中的 Thin Film 开关、厚度、IOR、吸收等参数全部需在目标中手动重建。与已支持的 `thinWalled`（薄壁）不同 | 无 |
| 法线/凹凸（`normal_bump`） | 7 种材质均映射，独立节点或 V-Ray 内嵌属性 | 同渲染器复用；物体空间法线转 Arnold/RenderMan 降级切线并 WARN；旧 `RedshiftNormalMap` 只保留路径且不复制贴图设置 | 法线与凹凸 |
| 置换（`displacementScale`、`displacementTexture`） | 7 种材质均配置（Arnold/V-Ray 原生 `displacementShader`，Redshift 真实节点，RenderMan `PxrDisplace`） | 同渲染器不改写；RenderMan 原生置换模式跳过并 WARN；向量置换省略并 WARN；Scale 写入失败只 WARN 并保留默认值 | 置换 |
| 颜色校正（CC） | 5 个 CC 节点配置，跨渲染器原地替换、同渲染器复用 | 参数级跳过逐项 WARN；目标模式/输入/角色/遮罩等关键失败阻止材质；共享 CC 改写会影响未选中材质 | 颜色校正节点转换 |
| 其他原生属性 | 未列入 `common.json` 的源材质属性不会被采集 | 包括 Thin Film、`PxrSurface` 的 MFP/未映射控件、V-Ray Legacy SSS、各向异性 `rotation`、Maya `colorCorrect` 未配置参数、其他渲染器的程序纹理/工具节点等；通常无告警，需手动检查。已配置的例外（限制、联合模型、原生模式等）按各节告警 | 通用限制 |

<a id="sss"></a>
### 次表面散射（SSS）

| 通用属性 | `aiOpenPBRSurface` | `aiStandardSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` | `PxrSurface` |
|---|---|---|---|---|---|---|---|
| `subsurfaceWeight` | `subsurfaceWeight` | `subsurface` | `ms_amount` | `subsurface_weight` | `ms_amount` | `translucencyAmount` | `subsurfaceGain` |
| `subsurfaceColor` | `subsurfaceColor` | `subsurfaceColor` | `ms_color0` | `subsurface_color` | `ms_color` | `translucencyColor` | `subsurfaceColor` |
| `subsurfaceRadius` | `subsurfaceRadius` | `subsurfaceRadius` | `ms_radius0` | `subsurface_radius` | `ms_radius` | — | — |
| `subsurfaceScale` | `subsurfaceRadiusScale` | `subsurfaceScale` | `ms_radius_scale` | `subsurface_radius_scale` | `ms_radius_scale` | — | — |

- **直接映射。** 权重与颜色在所有 7 种材质间按普通标量/颜色及颜色-权重配对传递（静态纯黑颜色搭配正权重会把权重归零并记 INFO）。`aiStandardSurface`、`aiOpenPBRSurface` 与 3 种 Redshift 材质拥有完整的权重、颜色、半径、缩放映射；它们互转时 SSS 属性直接传递，不产生 SSS 限制提示。
- **V-Ray 新旧模式。**
  - 目标 `VRayMtl`：只映射 `translucencyAmount`（权重）与 `translucencyColor`（颜色）。处理 `subsurfaceWeight` 时写入 `translucencyMode=6`（新版 SSS）前置条件；写入失败为关键失败，整个材质转换中止。转换不设置 `sssOn`（Legacy SSS 开关），也不创建 FastSSS 材质。
  - 源 `VRayMtl`：只读取 `translucencyAmount` 与 `translucencyColor`，不检查 `translucencyMode` 或 `sssOn`。若源材质使用 Legacy SSS（`sssOn` 等旧参数），转换不会迁移这些旧参数，也没有专门告警；请先在源材质改用新版 SSS 参数，或手动重建。
  - `VRayMtl` 声明 `subsurface` 限制消息 `Limited SSS support. Review scattering settings.`，不映射 `subsurfaceRadius`/`subsurfaceScale`。
- **PxrSurface 与 MFP。** `PxrSurface` 只映射 `subsurfaceGain`（权重）与 `subsurfaceColor`（颜色），没有 mean free path（MFP）、半径或缩放映射。其声明限制消息为 `Review mean free path and scene units.`；转入 `PxrSurface` 时源半径/缩放丢失并使用目标默认值，转出 `PxrSurface` 时目标半径/缩放使用目标默认值，MFP 与场景单位必须手动核对。
- **双向缺映射 / 双方均缺。** `PxrSurface ↔ VRayMtl` 的两个方向双方都缺 `subsurfaceRadius` 与 `subsurfaceScale`。限制提示只在“受限侧缺映射且另一侧存在该映射”时生成，因此这两个方向的 SSS 半径/缩放**没有任何限制提示、WARN 或 INFO**，两侧都使用各自默认设置，需要手动检查。权重与颜色仍按普通属性传递。
- **逐方向限制提示与告警条件。**

| 方向 | 缺失侧与提示内容 | 启用条件 | 启用时 | 未启用时 |
|---|---|---|---|---|
| `aiStandardSurface` / `aiOpenPBRSurface` / `RedshiftMaterial` / `RedshiftOpenPBRMaterial` / `RedshiftStandardMaterial` → `VRayMtl` | 目标缺 `subsurfaceRadius`、`subsurfaceScale`：`cannot be transferred to the target. Limited SSS support. Review scattering settings.` | 源材质 SSS 权重属性有连接、值非 0 或不可读；或源 `subsurfaceRadius`/`subsurfaceScale` 任一有连接 | 逐材质 WARN（code `channel_limit`）并写入 `issues`；目标保持默认散射设置 | 只记 INFO，不计入 `issues`；批次内同一提示只记一次，独立转换每次记 INFO |
| `VRayMtl` → 上述 5 种材质 | 源缺 `subsurfaceRadius`、`subsurfaceScale`：`missing on source, so target defaults will be used. Limited SSS support. Review scattering settings.` | 源 `translucencyAmount` 有连接、值非 0 或不可读（源没有半径/缩放映射，无法检测其连接） | 逐材质 WARN 并写入 `issues`；目标使用默认半径/缩放 | 只记 INFO（批次去重） |
| 上述 5 种材质 → `PxrSurface` | 目标缺 `subsurfaceRadius`、`subsurfaceScale`：`cannot be transferred to the target. Review mean free path and scene units.` | 源 SSS 权重有连接、值非 0 或不可读；或源半径/缩放任一有连接 | 逐材质 WARN 并写入 `issues`；目标使用默认值 | 只记 INFO（批次去重） |
| `PxrSurface` → 上述 5 种材质 | 源缺 `subsurfaceRadius`、`subsurfaceScale`：`missing on source, so target defaults will be used. Review mean free path and scene units.` | 源 `subsurfaceGain` 有连接、值非 0 或不可读（源没有半径/缩放映射） | 逐材质 WARN 并写入 `issues`；目标使用默认半径/缩放 | 只记 INFO（批次去重） |
| `PxrSurface` ↔ `VRayMtl` | 双方均缺半径/缩放 | 不适用 | 无告警、无 INFO | 无提示；需手动检查 |

- **重要边界：** 若 SSS 权重静态为 0、没有连接，且源半径/缩放（若存在映射）也没有连接，则限制处于未启用状态——即使半径/缩放本身是静态非默认常量，也只记 INFO（批次一次），不会逐材质 WARN。目标为 `VRayMtl` 且 `subsurfaceWeight` 数据存在时，`translucencyMode=6` 前置条件仍会执行，失败会中止材质。

<a id="emission-details"></a>
### 自发光

`emission_scale` 定义产生单位线性发光强度所需的原生除数 `D`；独立权重材质 `E = C × W / D`，折叠材质 `E = C / D`，转换倍率 `f = D_target / D_source` 只应用一次。当前声明：`aiOpenPBRSurface` 读取 `defaultArnoldRenderOptions.nitsPerUnit`（`aiOptions`，节点缺失默认 1000）；`RedshiftOpenPBRMaterial` 按 `redshiftOptions.enableUnits` 开启选 683、关闭选 1000（节点缺失默认 683）；其余材质固定为 1。设置节点读取失败、属性缺失或值非法时，跳过该材质的发光颜色与权重写入并记 WARN 与 `issues`，不把错误值直通。

| 源表示 | 目标表示 | 行为与损失 | 告警条件 |
|---|---|---|---|
| 独立颜色 + 权重 | 独立颜色 + 权重 | 颜色保留；静态权重写入 `W × f`（不钳制）；动态权重保留连接 | 权重有连接且 `f ≠ 1` 时逐材质 WARN 未应用倍率 |
| 独立颜色 + 权重 | 折叠颜色（`VRayMtl`） | 静态颜色与静态权重直接写入 `C × W × f`；静态权重为 0 时置黑（即使颜色有连接）且不告警；颜色有连接且有效权重 `W × f = 1` 时精确直通（含 CC）；其他情况保留可用颜色 | 颜色连接且 `W × f ≠ 1` 时 WARN 未折叠权重或未应用倍率；权重有连接时 WARN 丢失动态驱动（`f ≠ 1` 另告警倍率）；权重数据缺失/非法/非有限时置黑并 WARN |
| 折叠颜色（`VRayMtl`） | 独立颜色 + 权重 | 颜色原样传递；静态纯黑时目标权重为 0，其他常量或连接颜色目标权重为 `f`（非自发光配对为 1） | 无告警；无法还原原始独立颜色/权重因子或被静音的贴图，有效发光按当前颜色保持 |
| 折叠颜色 | 折叠颜色 | 常量写入 `C × f`；连接颜色保留连接 | 连接颜色且 `f ≠ 1` 时 WARN 未应用倍率（仅 `VRayMtl` 同类型，批次跳过） |

- **不创建辅助节点。** 除目标材质和真正的替换节点外，转换器不会为自发光创建 `multiplyDivide` 或任何补偿节点；常量直接计算，动态输入保留连接并逐材质 WARN。
- **RedshiftMaterial 目标权重连接。** 源发光权重有连接且成功接入 `RedshiftMaterial.emission_weight` 时，追加 WARN 提示 Redshift 渲染时可能忽略该着色器输入；常量权重或仅连接发光颜色不会触发此提醒。实渲已确认权重贴图会被忽略，但告警本身不能证明动画也会失效；请试渲权重不同的区域。
- **PxrSurface → VRayMtl。** `PxrSurface` 用 `glowColor × glowGain` 控制发光，`VRayMtl` 的对应插槽只有 `illumColor`；转换器直接相乘常量，不在贴图后添加乘法节点。

| `glowColor` | `glowGain` | 目标结果 | 损失类型 | 权重损失告警 |
|---|---|---|---|---|
| 常量 | 常量（含 0） | 写入两者乘积（权重 0 时黑色） | 条件保留 | 无 |
| 贴图 | 0 | 目标置黑，不保留贴图 | 确定丢失（有效发光为 0 正确，但贴图连接丢失） | 无 |
| 贴图 | 1 | 直接连接贴图 | 条件保留 | 无 |
| 贴图 | 0.5 | 保留贴图，纯发光亮度约为预期的 2 倍 | 近似/需手动检查 | 有 |
| 贴图 | 2 | 保留贴图，纯发光亮度约为预期的一半 | 近似/需手动检查 | 有 |
| 常量或贴图 | 贴图或动画驱动 | 保留可用颜色，目标不再跟随权重变化 | 确定丢失动态权重 | 有 |

`aiStandardSurface`、`aiOpenPBRSurface`、Redshift 材质的独立权重发光转到 `VRayMtl` 时遵循同一折叠规则；`aiOpenPBRSurface`/`RedshiftOpenPBRMaterial` 还会因 `f ≠ 1` 追加倍率未应用提示。满足“颜色有连接且 `W × f = 1`”时可精确直通；例如 `aiOpenPBRSurface → VRayMtl` 在默认 Arnold 除数 1000 时，静态权重 1000 才能精确直通，权重 1 会保留颜色并告警倍率未应用。反向转换只能得到合并后的颜色与按目标除数推导的权重，无法还原原来的独立权重、原始颜色或关闭的贴图。请在目标分支单独调整贴图输出或重建动画，避免改动其他材质共用的贴图。

<a id="aistandardsurface"></a>
### Arnold / aiStandardSurface

属性映射完整；同渲染器目标 `aiOpenPBRSurface` 复用已有凹凸/法线与 CC 链，不转换置换。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Emission (`emission`) | 权重有连接且单位倍率 ≠ 1（OpenPBR 默认除数 1000，本材质 1） | 条件保留：驱动保留，倍率未应用 | 是 |
| → `PxrSurface` | Metallic (`metalness`) | 有金属度常量或贴图（含 0） | 近似：联合模型写入反射参数；近似/统计/退化损失逐项 WARN；CC 驱动金属度/权重不近似并 WARN | 是 |
| → `PxrSurface` | Specular Weight/Color、Coat Weight/Color/IOR | 源值非中性或有连接（`specularWeight=1`、`specularColor=(1,1,1)`、`coatWeight` 静态 0 时的 `coatColor`/`coatIor` 除外） | 确定丢失：目标无映射，使用默认值 | 是 |
| → `PxrSurface` | Subsurface Radius/Scale | 目标无映射；源 SSS 权重有连接/非 0，或源半径/缩放有连接时启用 | 确定丢失：目标默认；启用逐材质 WARN，否则批次 INFO（见 SSS） | 是 / 批次 INFO |
| → `PxrSurface` | Fuzz Roughness (`sheenRoughness`) | 目标无映射；源 fuzz 权重有连接/非 0，或 `sheenRoughness` 有连接 | 确定丢失：目标默认；启用逐材质 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight（联合路径） | 源值非中性或有连接（`opacity≠1`、`transmissionWeight≠0`、`coatWeight≠0`） | 近似/需手动检查：额外提示 presence 与 RGB 不透明度、玻璃反射/折射、独立清漆权重不等价；`coatWeight` 非零另有缺失映射 WARN | 是 |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | 源权重有连接且成功接线 | 需手动检查：Redshift 可能忽略该着色器输入（常量权重不触发） | 是 |
| → `RedshiftOpenPBRMaterial` | Emission (`emission`) | 权重有连接且 f=683（单位开）或 1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `VRayMtl` | Emission (`emission` → `illumColor`) | 颜色有连接且有效权重 `W×f ≠ 1`（f=1），或权重有连接 | 条件保留/确定丢失：保留可用颜色；未折叠权重、未应用倍率或丢失动态驱动；静态常量直接相乘，静态权重 0 置黑且不告警 | 是（满足触发时） |
| → `VRayMtl` | Subsurface Radius/Scale | 目标缺半径/缩放；源权重有连接/非 0 或源半径/缩放有连接 | 确定丢失：目标默认散射设置；启用逐材质 WARN，否则批次 INFO（见 SSS） | 是 / 批次 INFO |

未列出的目标方向属性直接映射，没有本表列出的属性损失；仍需检查法线、置换、CC 与通用限制。

<a id="aiopenpbrsurface"></a>
### Arnold / aiOpenPBRSurface

属性映射完整；同渲染器目标 `aiStandardSurface` 复用已有凹凸/法线与 CC 链，不转换置换。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiStandardSurface` | Emission Luminance (`emissionLuminance`) | 权重有连接且单位倍率 ≠ 1（f=0.001） | 条件保留：驱动保留，倍率未应用 | 是 |
| → `PxrSurface` | Emission Luminance (`emissionLuminance`) | 权重有连接且单位倍率 ≠ 1（f=0.001） | 条件保留：驱动保留，倍率未应用 | 是 |
| → `PxrSurface` | Metallic (`baseMetalness`) | 有金属度常量或贴图（含 0） | 近似：联合模型写入反射参数；逐项 WARN；CC 驱动金属度/权重不近似并 WARN | 是 |
| → `PxrSurface` | Specular Weight/Color、Coat Weight/Color/IOR | 源值非中性或有连接（中性例外同 `aiStandardSurface`） | 确定丢失：目标无映射，使用默认值 | 是 |
| → `PxrSurface` | Subsurface Radius/Scale | 目标无映射；启用条件同 SSS 专节 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Fuzz Roughness (`fuzzRoughness`) | 目标无映射；源 fuzz 权重有连接/非 0 或 `fuzzRoughness` 有连接 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight（联合路径） | 源值非中性或有连接 | 近似/需手动检查：额外不等价提示；`coatWeight` 非零另有缺失映射 WARN | 是 |
| → `RedshiftMaterial` | Emission Luminance (`emissionLuminance`) | 权重有连接且 f=0.001 ≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | 源权重有连接且成功接线 | 需手动检查：Redshift 可能忽略该着色器输入 | 是 |
| → `RedshiftOpenPBRMaterial` | Emission Luminance (`emissionLuminance`) | 权重有连接且 f=0.683（开启单位）或 1（关闭单位）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `RedshiftStandardMaterial` | Emission Luminance (`emissionLuminance`) | 权重有连接且 f=0.001 ≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `VRayMtl` | Emission Luminance (`emissionLuminance` → `illumColor`) | 颜色有连接且有效权重 `W×f ≠ 1`（f=0.001），或权重有连接 | 条件保留/确定丢失：保留可用颜色；权重/倍率/动态驱动损失；静态权重 0 置黑不告警；默认除数 1000 时静态权重 1000 可精确直通 | 是（满足触发时） |
| → `VRayMtl` | Subsurface Radius/Scale | 目标缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认散射设置；启用 WARN，否则批次 INFO | 是 / 批次 INFO |

<a id="redshiftmaterial"></a>
### Redshift / RedshiftMaterial

属性映射完整。与 `RedshiftOpenPBRMaterial`、`RedshiftStandardMaterial` 同渲染器互转时复用已有凹凸/法线与 CC 链，不转换置换；除发光倍率/连接提示外属性直接传递。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Emission Weight (`emission_weight`) | 权重有连接且 f=1000 ≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `PxrSurface` | Metallic (`refl_metalness`) | 有金属度常量或贴图（含 0） | 近似：联合模型写入反射参数；逐项 WARN；CC 驱动金属度/权重不近似并 WARN | 是 |
| → `PxrSurface` | Specular Weight/Color、Coat Weight/Color/IOR | 源值非中性或有连接（中性例外同前） | 确定丢失：目标无映射，使用默认值 | 是 |
| → `PxrSurface` | Subsurface Radius/Scale | 目标无映射；启用条件同 SSS 专节 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Fuzz Roughness (`sheen_roughness`) | 目标无映射；源 fuzz 权重有连接/非 0 或 `sheen_roughness` 有连接 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight（联合路径） | 源值非中性或有连接 | 近似/需手动检查：额外不等价提示；`coatWeight` 非零另有缺失映射 WARN | 是 |
| → `RedshiftOpenPBRMaterial` | Emission Weight (`emission_weight`) | 权重有连接且 f=683（单位开）或 1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `VRayMtl` | Emission Weight (`emission_weight` → `illumColor`) | 颜色有连接且有效权重 `W×f ≠ 1`（f=1），或权重有连接 | 条件保留/确定丢失：保留可用颜色；未折叠权重或丢失动态驱动；静态权重 0 置黑不告警 | 是（满足触发时） |
| → `VRayMtl` | Subsurface Radius/Scale | 目标缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认散射设置；启用 WARN，否则批次 INFO | 是 / 批次 INFO |

<a id="redshiftstandardmaterial"></a>
### Redshift / RedshiftStandardMaterial

属性映射完整；同渲染器目标（`RedshiftMaterial`、`RedshiftOpenPBRMaterial`）复用已有凹凸/法线与 CC 链，不转换置换。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Emission Weight (`emission_weight`) | 权重有连接且 f=1000 ≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `PxrSurface` | Metallic (`metalness`) | 有金属度常量或贴图（含 0） | 近似：联合模型写入反射参数；逐项 WARN；CC 驱动金属度/权重不近似并 WARN | 是 |
| → `PxrSurface` | Specular Weight/Color、Coat Weight/Color/IOR | 源值非中性或有连接（中性例外同前） | 确定丢失：目标无映射，使用默认值 | 是 |
| → `PxrSurface` | Subsurface Radius/Scale | 目标无映射；启用条件同 SSS 专节 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Fuzz Roughness (`sheen_roughness`) | 目标无映射；源 fuzz 权重有连接/非 0 或 `sheen_roughness` 有连接 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight（联合路径） | 源值非中性或有连接 | 近似/需手动检查：额外不等价提示；`coatWeight` 非零另有缺失映射 WARN | 是 |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | 源权重有连接且成功接线 | 需手动检查：Redshift 可能忽略该着色器输入 | 是 |
| → `RedshiftOpenPBRMaterial` | Emission Weight (`emission_weight`) | 权重有连接且 f=683（单位开）或 1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `VRayMtl` | Emission Weight (`emission_weight` → `illumColor`) | 颜色有连接且有效权重 `W×f ≠ 1`（f=1），或权重有连接 | 条件保留/确定丢失：保留可用颜色；未折叠权重或丢失动态驱动；静态权重 0 置黑不告警 | 是（满足触发时） |
| → `VRayMtl` | Subsurface Radius/Scale | 目标缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认散射设置；启用 WARN，否则批次 INFO | 是 / 批次 INFO |

<a id="redshiftopenpbrmaterial"></a>
### Redshift / RedshiftOpenPBRMaterial

属性映射完整；与 `RedshiftMaterial`、`RedshiftStandardMaterial` 同渲染器互转时复用已有凹凸/法线与 CC 链，不转换置换。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiStandardSurface` | Emission Luminance (`emission_luminance`) | 权重有连接且 f=1/683（单位开）或 1/1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `aiOpenPBRSurface` | Emission Luminance (`emission_luminance`) | 权重有连接且 f=1000/683（单位开）或 1（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `PxrSurface` | Emission Luminance (`emission_luminance`) | 权重有连接且 f=1/683（单位开）或 1/1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `PxrSurface` | Metallic (`base_metalness`) | 有金属度常量或贴图（含 0） | 近似：联合模型写入反射参数；逐项 WARN；CC 驱动金属度/权重不近似并 WARN | 是 |
| → `PxrSurface` | Specular Weight/Color、Coat Weight/Color/IOR | 源值非中性或有连接（中性例外同前） | 确定丢失：目标无映射，使用默认值 | 是 |
| → `PxrSurface` | Subsurface Radius/Scale | 目标无映射；启用条件同 SSS 专节 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Fuzz Roughness (`fuzz_roughness`) | 目标无映射；源 fuzz 权重有连接/非 0 或 `fuzz_roughness` 有连接 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight（联合路径） | 源值非中性或有连接 | 近似/需手动检查：额外不等价提示；`coatWeight` 非零另有缺失映射 WARN | 是 |
| → `RedshiftMaterial` | Emission Luminance (`emission_luminance`) | 权重有连接且 f=1/683（单位开）或 1/1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | 源权重有连接且成功接线 | 需手动检查：Redshift 可能忽略该着色器输入 | 是 |
| → `RedshiftMaterial` | Reflection | 实渲观察：反射与发光同时作用 | 需手动检查：可能抬高暗部、削弱发光（取决于场景） | 否 |
| → `RedshiftStandardMaterial` | Emission Luminance (`emission_luminance`) | 权重有连接且 f=1/683（单位开）或 1/1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `VRayMtl` | Emission Luminance (`emission_luminance` → `illumColor`) | 颜色有连接且有效权重 `W×f ≠ 1`（f=1/683 或 1/1000），或权重有连接 | 条件保留/确定丢失：保留可用颜色；权重/倍率/动态驱动损失；静态权重 0 置黑不告警 | 是（满足触发时） |
| → `VRayMtl` | Subsurface Radius/Scale | 目标缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认散射设置；启用 WARN，否则批次 INFO | 是 / 批次 INFO |

<a id="vraymtl"></a>
### V-Ray / VRayMtl

`VRayMtl` 映射除 `subsurfaceRadius`、`subsurfaceScale`、`emissionWeight` 外的通用属性；`emissionColor` 折叠为 `illumColor`。以下两行适用于本材质作为源的所有 6 个目标：

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → 所有 6 个目标 | Specular/Coat/Fuzz Glossiness（`reflectionGlossiness`、`coatGlossiness`、`sheenGlossiness`） | 源 `useRoughness=0`（Glossiness 模式） | 条件保留：常量按 `1−x` 换算；有连接时在目标插槽前各新建一个 `reverse` 精确反转；`reverse` 创建/接线失败时保留未反转连接并 WARN；`useRoughness` 读取失败仅写 WARN 日志并按 Glossiness 保守反转（不进入 `issues`）；转回 V-Ray 时目标 `useRoughness=1`，原 Glossiness 模式不保留 | 部分 |
| → 所有 6 个目标 | Legacy SSS（`sssOn` 等） | 源使用 Legacy SSS | 确定丢失：只读取 `translucencyAmount`/`translucencyColor`，不检查 `sssOn`/`translucencyMode`；旧 SSS 参数不迁移 | 否 |

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Self-Illumination (`illumColor`) | 源为折叠颜色 | 确定丢失原始独立因子：静态纯黑目标权重为 0，其他常量或连接颜色目标权重为 f（本方向 1000）；有效发光按当前颜色保持，无法还原原始颜色/权重或被静音的贴图 | 否 |
| → `aiOpenPBRSurface` | Subsurface Radius/Scale | 源缺半径/缩放；源 `translucencyAmount` 有连接/非 0 或不可读时启用 | 确定丢失：目标默认半径/缩放；启用 WARN，否则批次 INFO（见 SSS） | 是 / 批次 INFO |
| → `aiStandardSurface` | Self-Illumination (`illumColor`) | 源为折叠颜色 | 确定丢失原始独立因子：静态纯黑目标权重为 0，其他常量或连接颜色目标权重为 1（f=1）；有效发光保持 | 否 |
| → `aiStandardSurface` | Subsurface Radius/Scale | 源缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认半径/缩放；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Self-Illumination (`illumColor` → `glowColor`/`glowGain`) | 源为折叠颜色 | 确定丢失原始独立因子：静态纯黑目标权重为 0，其他常量或连接颜色目标权重为 1（f=1）；有效发光保持 | 否 |
| → `PxrSurface` | Metallic | 源 `metallic` 经目标联合模型近似 | 近似：逐项 WARN；CC 驱动金属度/权重不近似并 WARN | 是 |
| → `PxrSurface` | Specular Weight/Color、Coat Weight/Color/IOR | 源值非中性或有连接（中性例外同前；`coatWeight` 非零另有联合提示） | 确定丢失：目标无映射，使用默认值 | 是 |
| → `PxrSurface` | Fuzz Roughness (`sheenGlossiness`) | 目标无映射；源 fuzz 权重（`sheenColorAmount`）有连接/非 0，或 `sheenGlossiness` 有连接 | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `PxrSurface` | Subsurface Radius/Scale | 双方均缺半径/缩放 | 确定丢失：双方使用各自默认；无限制提示 | 否（无提示） |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight（联合路径） | 源值非中性或有连接（`opacity≠1`、`transmissionWeight≠0`、`coatWeight≠0`） | 近似/需手动检查：额外提示 presence 与 RGB 不透明度、玻璃反射/折射、独立清漆权重不等价 | 是 |
| → `RedshiftMaterial` | Self-Illumination (`illumColor`) | 源为折叠颜色 | 确定丢失原始独立因子：静态纯黑目标权重为 0，其他常量或连接颜色目标权重为 1；有效发光保持 | 否 |
| → `RedshiftMaterial` | Subsurface Radius/Scale | 源缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认半径/缩放；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `RedshiftOpenPBRMaterial` | Self-Illumination (`illumColor`) | 源为折叠颜色 | 确定丢失原始独立因子：静态纯黑目标权重为 0，其他常量或连接颜色目标权重为 f（本方向 683 或 1000，取决于单位开关）；有效发光按当前颜色保持 | 否 |
| → `RedshiftOpenPBRMaterial` | Subsurface Radius/Scale | 源缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认半径/缩放；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → `RedshiftStandardMaterial` | Self-Illumination (`illumColor`) | 源为折叠颜色 | 确定丢失原始独立因子：静态纯黑目标权重为 0，其他常量或连接颜色目标权重为 1；有效发光保持 | 否 |
| → `RedshiftStandardMaterial` | Subsurface Radius/Scale | 源缺半径/缩放；启用条件同 SSS 专节 | 确定丢失：目标默认半径/缩放；启用 WARN，否则批次 INFO | 是 / 批次 INFO |

<a id="pxrsurface"></a>
### RenderMan / PxrSurface

`PxrSurface` 缺少 `metallic`、`specularWeight`、`specularColor`、`coatWeight`、`coatColor`、`coatIor`、`subsurfaceRadius`、`subsurfaceScale`、`fuzzRoughness` 的直接映射；`metallic` 由联合模型替代。`PxrSurface` 的两条声明限制消息为 `Review mean free path and scene units.`（SSS）与 `Cone angle and roughness are not interchangeable.`（Fuzz）。同渲染器转换跳过。

以下限制适用于本材质作为源的 6 个目标（目标列用“所有 6 个目标”表示）：

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → 所有 6 个目标 | Metallic（反向推断） | 源 `PxrSurface` 金属度模型 | 近似/需手动检查：模板/参数/贴图检查拒绝时跳过推断，目标金属度保持默认；成功时恢复近似输入并告警匹配族、退化、不可唯一验证或静态统计；每次至少一条 WARN | 是 |
| → 所有 6 个目标 | Specular Weight/Color、Coat Weight/Color/IOR | 源无映射 | 确定丢失：目标使用默认值；不产生缺失映射告警 | 否（需手动检查） |
| → 所有 6 个目标 | Subsurface Radius/Scale | 源无映射；目标为 5 种完整 SSS 材质时见 SSS 专节；目标为 `VRayMtl` 时双方均缺 | 确定丢失：目标默认；5 个方向启用 WARN/未启用批次 INFO；`VRayMtl` 方向无提示 | 是 / 批次 INFO（`VRayMtl` 方向：否） |
| → 所有 6 个目标 | Fuzz Roughness | 源无映射；目标均有映射；源 fuzz 权重有连接/非 0（源无 `fuzzRoughness` 映射，无法检测其连接） | 确定丢失：目标默认；启用 WARN，否则批次 INFO | 是 / 批次 INFO |
| → 所有 6 个目标 | Opacity / Transmission Weight（联合路径） | 源值非中性或有连接 | 近似/需手动检查：额外提示 presence 与 RGB 不透明度、玻璃反射/折射控制不等价；源无 `coatWeight` 映射，不触发清漆联合提示 | 是 |

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Glow Gain (`glowGain`) | 权重有连接且 f=1000 ≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | 源权重有连接且成功接线 | 需手动检查：Redshift 可能忽略该着色器输入 | 是 |
| → `RedshiftOpenPBRMaterial` | Glow Gain (`glowGain`) | 权重有连接且 f=683（单位开）或 1000（单位关）≠ 1 | 条件保留：驱动保留，倍率未应用 | 是 |
| → `RedshiftOpenPBRMaterial` | Specular Weight（目标默认高光） | 实渲观察：目标保留默认高光 | 需手动检查：发光为 0 的区域仍可能有亮度（取决于场景） | 否 |
| → `VRayMtl` | Emission (`glowColor` × `glowGain` → `illumColor`) | 见自发光中的 PxrSurface→VRayMtl 表 | 条件保留/确定丢失：按表降级 | 是（按表） |

### 按目标材质复核

#### 目标材质前置条件

转入 `VRayMtl` 时，材质前置条件 `useRoughness=1`、`reflectionColor=(1,1,1)` 写入失败为关键失败；处理 `subsurfaceWeight` 时 `translucencyMode=6` 写入失败同样为关键失败，材质不提交。`sssOn` 不修改。转入 `RedshiftMaterial` 时，材质前置条件 `refl_brdf=1`、`coat_brdf=1` 及处理金属度时的 `refl_fresnel_mode=2` 失败为关键失败。

#### 自发光：RedshiftMaterial 已接线却不生效

Redshift 渲染时可能忽略 `emission_weight` 的着色器输入。转换器保留 Maya 接线，对成功接入该插槽的上游驱动发出提醒。实渲已确认权重贴图被忽略；告警本身不能证明动画也会失效。常量权重或仅连接发光颜色不会触发此提醒。请试渲权重不同的区域，必要时改用常量权重，将变化合入发光颜色。

#### 金属度与反射

- **转入 `PxrSurface`（常量近似）。** 任意常量金属度（包括 0）都会按配置的 Artistic Fresnel 模型写入反射参数并逐材质 WARN。常量越界会夹紧并告警；`m=1` 时目标基色权重不可观测；连接 `baseColor` 处于中间 `m` 时正面反射使用贴图线性均值（不可读回退 `f0`）并告警；连接 `baseColorWeight` 在中间 `m` 使用线性均值、`m=1` 时断开并告警；非法权重按 `B=1` 告警。`metallic` 或 `baseColorWeight` 上游有 CC 时不近似并 WARN；`baseColor` 上游 CC 链转换失败会让材质失败。联合路径还会对非中性/有连接的 `opacity`、`transmissionWeight`、`coatWeight` 发出不等价 WARN（见上表）。
- **转入 `PxrSurface`（贴图近似）。** 只有静态非交错 PNG（1 位/8 位灰度或 8 位 RGB，≤4096×4096，路径绝对、文件设置中性、色彩空间受支持）才参与统计；直接透明度路径还要求 Raw 单通道 `outColorR` 反值透明度且 `baseColorWeight` 为常量 1。否则使用线性均值常量回退，或不可读时按保守 `m=0` 回退；空间金属度变化、局部反射混合、色域补偿、贴图实时性和部分低金属度响应会丢失，均记 WARN。贴图统计为静态结果，修改贴图后需重新转换。
- **转出 `PxrSurface`（反向推断）。** 模板/开关/边缘色/指数/基色/正面反射/权重任一项不满足时拒绝推断并 WARN，目标金属度不写入（保持目标材质默认值），基色与权重仍按普通属性传递。成功时也会 WARN：手工搭建的同公式材质无法区分；基色各通道接近 `f0` 时正面没有独立金属度证据；`m=1` 时基色权重按 1 假设；`diffuseGain=0` 且 `m<1` 时恢复权重 0；`m` 接近 1 时恢复病态；贴图族假设规范 `outColorR` 通道且正向近似损失仍存在。详见[金属度转换条件](reference/CONVERSION_zh.md#metallic)。

#### 没有对应告警也要试渲或手动检查的情况

- `PxrSurface` → `RedshiftOpenPBRMaterial`：目标默认高光可能让发光为零的区域仍有亮度。
- `RedshiftOpenPBRMaterial` → `RedshiftMaterial`：反射模型可能同时抬高暗部、削弱发光；请先关闭发光对比反射，再恢复发光检查亮度，避免用统一倍率补偿。
- `PxrSurface` → 其他目标：源缺失的 `specularWeight`、`specularColor`、`coatWeight`、`coatColor`、`coatIor` 使用目标默认值且无告警。
- `PxrSurface` ↔ `VRayMtl`：双方均缺 SSS 半径/缩放，无限制提示。
- `VRayMtl` 源使用 Legacy SSS、所有材质的 Thin Film、各向异性旋转、`PxrSurface` MFP、其他渲染器原生程序纹理/工具节点、旧 `RedshiftNormalMap` 的 UV/翻转/色彩空间设置、`colorCorrect` 未配置参数：均无自动告警，详见相应章节。

上述两条实渲现象来自[材质实渲验证](verification/MATERIALS_zh.md#emission-conversion)，具体偏差取决于场景。

## 二、颜色校正节点转换

跨渲染器转换时，某个参数被跳过，其他可表达的参数与接线仍会保留；同一渲染器内直接复用原 CC 链，不改写网络。源与目标模式不同、目标写入/回读失败或守卫不满足时只跳过该参数并记 WARN `issues`；目标模式配置/切换、节点创建、输入、输出角色、遮罩等关键失败会让整个材质失败并回滚该材质的 CC 边。源模式缺失、受驱动、读取失败、无匹配、歧义或不支持（如 Redshift `xsiMode=true`、V-Ray `advanced_printer`）时记 WARN 且不推导参数，但仍创建并接线目标 CC。

通用规则：

- **算法与范围。** 跨族算法（如 `hsv_scale` 与 `midpoint_scale`、线性对比度与 `power` 对比度）记 `algorithm_mismatch` / `unsupported_algorithm` 并跳过该参数；`writable: false` 的参数只检测/报告；`accepts`、`range` 和派生属性守卫不满足时跳过该参数并 WARN。
- **统一 RGB 要求。** 目标为标量广播（如 Redshift `level`、V-Ray `broadcast_float`）或 RenderMan 统一 RGB 控件时，非统一 RGB 或负值（RenderMan 的增益/偏移/对比度等）会被拒绝并跳过该参数。
- **输出角色与遮罩。** Redshift 与 RenderMan CC 没有 Alpha 输出角色；转换带 Alpha 角色的 CC 链到这些目标会以 `output_role_missing` 关键失败，不创建目标 CC、保持源网络不动。`PxrColorCorrect` 作为源时，`inputMask` 必须存在、未受驱动、可读且等于 1，否则以 `unsupported_mask` 关键失败。
- **参数失败与派生恢复。** 普通目标参数写入、回读或范围核对失败只记 WARN `issues` 并保留其他参数与接线；但同一原生 CC 的链接派生参数组（如 V-Ray `advanced_gain` 的 Gamma/对比度与 `adv_base`/`adv_brightness`）写入或回读失败会尝试恢复，无法确认恢复时以 `recovery_failed` 关键失败中止该材质并回滚其 CC 边。
- **共享与旧节点。** 跨渲染器原地替换会改写所有下游连接（含未选中的共享材质），旧 CC 和中间节点保留；转换前先保存场景。整批共享一个 Undo chunk，单材质失败只回滚该材质改写的 CC 边。

<a id="aicolorcorrect"></a>
### aiColorCorrect

同渲染器（Arnold 目标）直接复用原 CC 链，不转换。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `RedshiftColorCorrection` | Gain | 非统一 RGB（目标 `level` 为标量广播） | 确定丢失：跳过增益 | 是 |
| → `RedshiftColorCorrection` | Offset | 非中性 | 确定丢失：目标无 offset 映射，跳过 | 是 |
| → `RedshiftColorCorrection` | Gamma / Contrast / Saturation / Hue | 任一非中性（Saturation 另受源 `S∈[0,1]` 限制） | 确定丢失：目标仅检测/不可写，跳过对应参数 | 是 |
| → `VRayColorCorrection` | Saturation | S ≠ 1 | 确定丢失：跳过饱和度（算法族不匹配/仅检测） | 是 |
| → `VRayColorCorrection` | Contrast | 源 pivot 缺失、不可读或不等于 0.5，或目标选中 `advanced_gain` | 确定丢失：跳过对比度（pivot 不匹配或线性/power 算法不匹配） | 是 |
| → `VRayColorCorrection` | Gamma | Gamma 不在 {1.5, 2.0}，或不满足 `gain∈{1,1.25,2}`、`saturation=1`、`offset=0`、`contrast=1`、`hue=0` | 确定丢失：跳过 Gamma（源守卫拒绝；目标 `advanced_gain` 另有组合守卫并与对比度共用 `adv_contrast`） | 是 |
| → `VRayColorCorrection` | Hue | 目标选中 `advanced_gain` 时非中性 | 确定丢失：跳过色相旋转（该模式 hue 仅检测） | 是 |
| → `VRayColorCorrection` | Gain / Offset | 非统一 RGB 或超出所选目标模式范围（`standard` offset [-1,1]；`advanced_gain` gain [-10,10]、offset [-2,2]） | 确定丢失：跳过对应参数 | 是 |
| → `PxrColorCorrect` | Saturation | S 不在 [0,1]（S>1 或 S<0） | 确定丢失：跳过饱和度 | 是 |
| → `PxrColorCorrect` | Contrast | 非中性 | 确定丢失：跳过对比度（线性与 RenderMan power 算法不匹配） | 是 |
| → `PxrColorCorrect` | Gamma | Gamma 不在 {1.5, 2.0}，或不满足源组合守卫 | 确定丢失：跳过 Gamma | 是 |
| → `PxrColorCorrect` | Gain / Offset | 非统一 RGB 或负值（RenderMan 要求统一非负） | 确定丢失：跳过对应参数 | 是 |

<a id="redshiftcolorcorrection"></a>
### RedshiftColorCorrection

源模式为 `default`（`xsiMode=false, updatedMode=false`）或 `updated`（`xsiMode=false, updatedMode=true`）；`xsiMode=true` 不匹配并 WARN。目标 Redshift 只创建 `default` 模式；同渲染器复用原链。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiColorCorrect` | Contrast | Default / Updated：原生 Contrast ≠ 0.5（通用对比度 ≠ 1） | 确定丢失：源与目标均仅检测，跳过对比度 | 是 |
| → `aiColorCorrect` | Saturation | Default：S ≠ 1；Updated：S 不在 [0,1] | 确定丢失：跳过饱和度 | 是 |
| → `aiColorCorrect` | Gamma | Default：非中性；Updated：Gamma 不在 {1.5, 2.0}、Level 不在 {1,1.25,2}，或 Arnold 组合守卫（其他参数非中性）不满足 | 确定丢失：跳过 Gamma | 是 |
| → `aiColorCorrect` | Hue | 非中性（两模式源侧均仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `aiColorCorrect` | Gain | Updated：Level < 0 | 确定丢失：跳过增益（源 `accepts` 拒绝负值） | 是 |
| → `VRayColorCorrection` | Contrast | Default / Updated：原生 Contrast ≠ 0.5 | 确定丢失：跳过对比度 | 是 |
| → `VRayColorCorrection` | Saturation | Default / Updated：S ≠ 1 | 确定丢失：跳过饱和度（目标 V-Ray 饱和度算法族不匹配/仅检测） | 是 |
| → `VRayColorCorrection` | Gamma | Default：非中性；Updated：不满足源 Gamma/Level 守卫 | 确定丢失：跳过 Gamma | 是 |
| → `VRayColorCorrection` | Hue | 非中性（源侧仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `VRayColorCorrection` | Gain | Level < 0（Updated 源侧拒绝）或 Level < -10 / Level > 10（Default / Updated 超出目标 `advanced_gain` [-10,10]） | 确定丢失：跳过增益 | 是 |
| → `PxrColorCorrect` | Contrast | Default / Updated：原生 Contrast ≠ 0.5 | 确定丢失：源与目标均仅检测（且算法族不匹配），跳过对比度 | 是 |
| → `PxrColorCorrect` | Saturation | Default：S ≠ 1；Updated：S 不在 [0,1] | 确定丢失：跳过饱和度 | 是 |
| → `PxrColorCorrect` | Gamma | Default：非中性；Updated：不满足源 Gamma/Level 守卫 | 确定丢失：跳过 Gamma | 是 |
| → `PxrColorCorrect` | Hue | 非中性（源侧仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `PxrColorCorrect` | Gain | Level < 0（Default 源侧未拦截但目标 RenderMan 要求非负；Updated 源守卫拒绝） | 确定丢失：跳过增益 | 是 |

<a id="vraycolorcorrection"></a>
### VRayColorCorrection

源模式可识别 `standard`、`advanced_gain`、`advanced_fstops`；`advanced_printer` 不支持并 WARN。目标按顺序尝试 `advanced_gain`、`standard`，`advanced_fstops` 只作源模式。源 `advanced_gain` 的对比度依赖链接 `adv_base` 为正且对比度 ≥ 0.01；缺失/受驱动/非正或越界时跳过对比度并 WARN。同渲染器复用原链。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiColorCorrect` | Saturation | 原生 Saturation ≠ 0（通用饱和度 ≠ 1） | 确定丢失：跳过饱和度（算法族不匹配/仅检测） | 是 |
| → `aiColorCorrect` | Contrast | `advanced_gain`（power 与 Arnold linear 不匹配）或 `advanced_fstops`（仅检测），或 `advanced_gain` 的 `adv_base`/对比度守卫失败 | 确定丢失：跳过对比度 | 是 |
| → `aiColorCorrect` | Hue | `advanced_gain` / `advanced_fstops` 模式下非中性（仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `RedshiftColorCorrection` | Saturation | 原生 Saturation ≠ 0 | 确定丢失：跳过饱和度 | 是 |
| → `RedshiftColorCorrection` | Contrast | 非中性（Redshift 目标仅检测；`advanced_fstops` 源侧仅检测） | 确定丢失：跳过对比度 | 是 |
| → `RedshiftColorCorrection` | Hue | 非中性（`standard` 源可写但目标仅检测；advanced 模式源侧仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `RedshiftColorCorrection` | Offset | 非中性 | 确定丢失：目标无 offset 映射，跳过 | 是 |
| → `PxrColorCorrect` | Saturation | 原生 Saturation ≠ 0 | 确定丢失：跳过饱和度 | 是 |
| → `PxrColorCorrect` | Contrast | `standard`（linear 与 RenderMan power 不匹配）或 `advanced_fstops`（仅检测）；`advanced_gain` 的 `adv_base`/对比度守卫失败 | 确定丢失：跳过对比度 | 是 |
| → `PxrColorCorrect` | Hue | `advanced_gain` / `advanced_fstops` 非中性（仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `PxrColorCorrect` | Offset | 负值（RenderMan 要求统一非负） | 确定丢失：跳过偏移 | 是 |
| → `PxrColorCorrect` | Gain | `advanced_gain` 负增益（RenderMan 要求非负） | 确定丢失：跳过增益 | 是 |

<a id="pxrcolorcorrect"></a>
### PxrColorCorrect

源模式 `default`；`inputMask` 必须存在、未受驱动、可读且等于 1，否则关键失败。源 HSV 向量的 value 分量必须为 1，否则色相与饱和度同时被源守卫拒绝并 WARN。`offset` 依赖链接 `outputMax = outputMin + 1`，缺失或不一致时跳过并 WARN。同渲染器复用原链。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiColorCorrect` | Contrast | 非中性 | 确定丢失：跳过对比度（power 与 Arnold linear 不匹配） | 是 |
| → `aiColorCorrect` | Gamma | 非中性但不满足 Arnold 的 Gamma∈{1.5,2.0} 及 gain/saturation/offset/contrast/hue 组合守卫 | 确定丢失：跳过 Gamma | 是 |
| → `aiColorCorrect` | Saturation | S 不在 [0,1] | 确定丢失：跳过饱和度 | 是 |
| → `aiColorCorrect` | Gain / Offset | 源守卫失败：gain 非统一/负值；offset 非统一/负值，或 `outputMax` 缺失/不等于 `outputMin+1` | 确定丢失：跳过对应参数 | 是 |
| → `aiColorCorrect` | HSV value 分量 | value 分量非 1 | 确定丢失：同时跳过色相与饱和度 | 是 |
| → `RedshiftColorCorrection` | Offset | 非中性 | 确定丢失：目标无映射，跳过 | 是 |
| → `RedshiftColorCorrection` | Gamma | 非中性（目标仅检测；源守卫失败同样跳过） | 确定丢失：跳过 Gamma | 是 |
| → `RedshiftColorCorrection` | Contrast | 非中性（目标仅检测；源守卫失败同样跳过） | 确定丢失：跳过对比度 | 是 |
| → `RedshiftColorCorrection` | Saturation | S ≠ 1（有效 [0,1) 时目标仅检测；S 不在 [0,1] 源守卫拒绝） | 确定丢失：跳过饱和度 | 是 |
| → `RedshiftColorCorrection` | Hue | 非中性（目标仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `RedshiftColorCorrection` | Gain | 源守卫失败：非统一 RGB/负值 | 确定丢失：跳过增益 | 是 |
| → `VRayColorCorrection` | Saturation | S ≠ 1 | 确定丢失：跳过饱和度（算法族不匹配/仅检测） | 是 |
| → `VRayColorCorrection` | Gamma | Gamma 不在 {1.5,2.0} 或不满足 gain∈{1,1.25,2}/offset=0；或与对比度同时非中性（共用 `adv_contrast`） | 确定丢失：跳过 Gamma（与对比度共用 `adv_contrast` 时无法同时表示，冲突参数被跳过） | 是 |
| → `VRayColorCorrection` | Contrast | 与 Gamma 同时非中性（共用 `adv_contrast`），或 pivot/对比度守卫失败（pivot ≤0、对比度 <0.01 等） | 确定丢失：跳过对比度（与 Gamma 冲突时无法同时表示，冲突参数被跳过） | 是 |
| → `VRayColorCorrection` | Offset | offset > 2（超出 `advanced_gain` [-2,2]；源侧负值已拒绝） | 确定丢失：跳过偏移 | 是 |
| → `VRayColorCorrection` | Gain | gain > 10（超出 `advanced_gain` [-10,10]；源侧负值已拒绝） | 确定丢失：跳过增益 | 是 |
| → `VRayColorCorrection` | Hue | 目标选中 `advanced_gain` 时非中性（该模式 hue 仅检测） | 确定丢失：跳过色相旋转 | 是 |
| → `VRayColorCorrection` | Gain / Offset / Gamma / Contrast | 源参数守卫失败（非统一 RGB、负值、`outputMax` 不一致、HSV value≠1、对比度/pivot 范围等） | 确定丢失：跳过对应参数 | 是 |

<a id="colorcorrect"></a>
### colorCorrect

Maya `colorCorrect` 只作为源 CC 识别（Maya 没有材质目标，不会成为转换目标）。配置只映射 4 个参数，且全部 `writable: false`：`gain→valGain`、`offset→colOffset`、`saturation→satGain`、`hue→hueShift`。

| 目标 | 属性 | 触发条件 | 转换损失 | 自动告警 |
|---|---|---|---|---|
| → `aiColorCorrect` | Gain / Offset / Saturation / Hue（仅已配置的 4 项） | 任一偏离中性（gain≠1、offset≠0、saturation≠1、hue≠0） | 确定丢失：只检测，不写入；无其他关键失败时目标 CC 仍创建并接线，参数为默认/中性 | 是 |
| → `RedshiftColorCorrection` | Gain / Offset / Saturation / Hue（仅已配置的 4 项） | 任一偏离中性 | 确定丢失：只检测，不写入 | 是 |
| → `VRayColorCorrection` | Gain / Offset / Saturation / Hue（仅已配置的 4 项） | 任一偏离中性 | 确定丢失：只检测，不写入 | 是 |
| → `PxrColorCorrect` | Gain / Offset / Saturation / Hue（仅已配置的 4 项） | 任一偏离中性 | 确定丢失：只检测，不写入 | 是 |

未配置的 Maya `colorCorrect` 原生参数（如 gamma、contrast 等）不会被采集、报告或写入，也没有自动告警；请在目标 CC 中手动重建。

### 如何复核校色

- **`RedshiftColorCorrection`（Updated）或 `aiColorCorrect` → `VRayColorCorrection`**：两端计算饱和度的方式不同。源 Saturation 为 `0` 时，目标可能重新出现颜色；为 `0.7` 时，降低饱和度的效果会丢失。`1` 是中性值。请对照原图调整目标饱和度，同时检查灰阶亮度。日志可查 `algorithm_mismatch` 或 `unsupported_algorithm`。
- **`RedshiftColorCorrection` 的 Contrast**：Default 和 Updated 两种模式都只检测对比度。请对照暗部细节和高光过渡重新调整。
- **RenderMan 幂对比度与 Arnold/标准 V-Ray 线性对比度**：算法族不匹配，非中性对比度会被跳过并 WARN；`V-Ray advanced_gain` 与 `PxrColorCorrect` 的幂对比度可互通，但需要正的 pivot 和满足守卫。
- **Maya `colorCorrect`**：输入贴图仍可传递，但不会复制该节点的校色参数。请对照源节点重建调色效果。

更多组合见[颜色校正转换](reference/COLOR_CORRECTION_zh.md)。

<a id="normals"></a>
## 三、法线与凹凸

| 情况 | 影响/损失 | 自动告警 |
|---|---|---|
| 同渲染器转换（`aiOpenPBRSurface ↔ aiStandardSurface`、3 种 Redshift 材质互转） | 直接复用已有凹凸/法线节点并重连目标材质，不复制节点、不改变模式 | 无 |
| 跨渲染器独立节点 ↔ V-Ray 内嵌属性 | 转换模式、Scale、输入与输出；旧节点保留。节点创建、Scale/模式写入、输入或输出连接失败为关键失败，材质失败 | 失败时 ERROR |
| 物体空间法线 → Arnold `aiNormalMap` 或 RenderMan `PxrNormalMap` | 目标不支持物体空间开关，回退到默认切线空间；不重新烘焙贴图，需换用与目标空间匹配的法线贴图 | 是（WARN issue） |
| 物体空间法线 → Maya、Redshift、V-Ray | 保留物体空间与开关值 | 无 |
| 源法线空间未知（不同类型节点或没有空间开关） | 目标按默认模式/空间处理 | 无 |
| 旧版 `RedshiftNormalMap` → 跨渲染器物化 `file` | 只保留 `tex0` 路径并创建默认 `file`/`place2dTexture`（或复用旧 p2d）；不复制 `repeats`、`wrap`、`uvSet`、`flipY`、`unbiasedNormalMap`，也不设置色彩空间；需手动检查 UV 与色彩空间。`tex0` 为空时跳过且不创建节点 | 否（仅物化失败为关键失败 ERROR） |
| 旧版 `RedshiftNormalMap` → 同渲染器 | 直接复用旧节点，不物化 | 无 |
| 源凹凸/法线缺少可用输入连接 | 跳过凹凸/法线转换 | 是（WARN issue `check embedded texture paths`） |
| 源模式或 Scale 读取失败 | 只写 WARN 日志；Scale 使用目标默认值，模式可能按默认处理，不保证进入材质 `issues`，需手动复核 | 部分（日志 WARN） |
| 内嵌路径物化失败（创建 `file`、写路径、p2d 创建/连接失败） | 整个材质转换失败，已创建的新节点保留 | 关键失败（ERROR） |

<a id="displacement"></a>
## 四、置换

| 情况 | 影响/损失 | 自动告警 |
|---|---|---|
| 同渲染器转换 | 不改写着色组上的置换连接；同渲染器只切换表面材质 | 无 |
| Arnold ↔ V-Ray（两端均为原生 `displacementShader`） | 不创建新节点，保留原连接；若源置换位于与目标不同的槽位则保持原槽位并提示（当前配置均为标准槽位） | 槽位不同时 WARN |
| 跨渲染器转入 Arnold/V-Ray/Redshift/RenderMan | 创建目标置换节点并复制贴图连接与 Scale；同一材质内共享相同源贴图与 Scale 的多个 SG 复用同一目标节点 | 无 |
| RenderMan → Arnold、Redshift 或 V-Ray | 源置换贴图上游历史匹配 RenderMan `native_patterns`（如 `PxrTexture`、`PxrDispTransform`）时跳过该 SG 的置换转换；旧连接保留在源槽位，目标渲染器可能没有置换；历史查询失败为关键失败 | 是（WARN issue） |
| `PxrDisplace` 向量输入（`dispVector`、`modelDispVector`）有连接或非零 | 省略向量置换，仅传递标量置换；检查向量输入失败为关键失败 | 是（WARN issue） |
| 目标 Scale 写入失败 | 目标节点保留默认 Scale，需手动核对高度 | 是（WARN issue） |
| 源 Scale 读取失败 | 使用默认 Scale 1.0 | 是（WARN issue） |
| 源置换节点没有贴图连接 | 跳过，不创建空节点（若向量输入或 Scale 读取另有问题，仍按对应行告警） | 否（SKIP 日志，其他读取问题除外） |
| 源读取失败、目标槽位读取失败或已有无关节点、节点创建/贴图连接失败、无可用输出属性、提交失败 | 材质转换失败（置换准备失败在任何 SG 改接前中止；提交失败参与回滚），已创建节点保留 | 关键失败（ERROR） |

<a id="general"></a>
## 五、通用限制

- **共享上游与旧节点。** 转换不复制贴图或上游节点，目标与源共享同一批 `file`/工具/中间节点；修改共享贴图会影响所有使用它的材质。旧源材质、凹凸/法线、CC、中间节点和置换节点均保留。除目标材质与真正的替换节点外，转换器只为有连接的 Glossiness 转 Roughness 新建 `reverse`，不为其他效果创建辅助节点。
- **Alpha Is Luminance。** 仅在材质转换与着色组提交成功后执行。目标为 Arnold 或 V-Ray 时，会沿目标属性递归追踪上游（跳过 `opacity`、`displacementScale`、`displacementTexture`，深度上限 10），把找到的源 `file.alphaIsLuminance` 设为开启；这会修改共享源 `file` 节点，可能影响其他材质。目标为 Redshift 或 RenderMan 时跳过（DEBUG，无告警）；源为跨渲染器导出的 `PxrSurface` 时也跳过（DEBUG）。属性锁定、受驱动或写入失败会记 WARN 与 `issues`；追踪过程中的查询失败只记 WARN 日志，不进入 `issues`；工具不解锁或断开驱动。
- **贴图输出回退。** `smart_connect` 在直接连接失败时依次尝试节点的 `outColor`、`outAlpha` 输出；回退成功只记 INFO，不写入 `issues`，可能改变实际使用的贴图输出插口，请检查目标连接。颜色写入标量目标失败时回退取首通道，同样只记 INFO。
- **类型与数值规则。** 标量写入颜色目标时广播为 `(v,v,v)`；非有限标量拒写并 WARN；颜色/标量写入失败、目标插槽不存在、属性读取失败或不支持的值类型会记 WARN 与 `issues`。源颜色为静态纯黑且权重静态大于 0 时，权重在内存中归零并记 INFO，不告警。
- **各向异性符号与旋转。** Arnold（`specularRoughnessAnisotropy`/`specularAnisotropy`）与 RedshiftOpenPBR 为无符号 `[0,1]`；V-Ray 与 RedshiftMaterial 为有符号 `[-1,1]`。负值源转到无符号目标写入失败并记 WARN `issues`，方向信息丢失；各向异性 `rotation` 在所有材质间都不参与转换，也没有自动告警。IOR 仅直接复制，不做折射率模型换算。
- **外来原生节点。** 跨渲染器导出时只检查已采集材质属性连接的上游历史：匹配其他渲染器 `native_patterns`（当前为 RenderMan 的 `PxrTexture`、`PxrRemap`、`PxrDispTransform`、`PxrMetallicWorkflow`、`PxrMix`、`PxrArithmetic`、`PxrLayer`、`PxrLayerMixer`）时记 WARN `Native pattern ... may not evaluate in ...`，不断开也不改写节点；历史查询失败记 `Unverified upstream pattern` WARN。其他渲染器没有声明 `native_patterns`，其程序纹理/工具节点以及未连接到已采集属性的上游节点不会被此检查发现，需手动检查。
- **关键失败汇总。** 目标材质前置条件失败（Redshift `refl_brdf`/`coat_brdf` 或金属度 `refl_fresnel_mode=2`；V-Ray `useRoughness=1`、`reflectionColor=(1,1,1)` 或 SSS `translucencyMode=6`）、凹凸/法线或置换关键失败、CC 关键失败（含派生参数组恢复失败）、着色组快照不可读、目标插槽已有无关连接、提交失败都会让该材质 `converted=False`，记 ERROR，不提交新接线并回滚已改写的 CC 边/已触碰插槽。已创建的新节点保留在场景中供检查。
- **无告警的手动检查清单。** Thin Film；`PxrSurface` 作为源时缺失的 `specularWeight`/`specularColor`/`coatWeight`/`coatColor`/`coatIor`；`PxrSurface ↔ VRayMtl` 的 SSS 半径/缩放；V-Ray Legacy SSS；`PxrSurface` MFP；各向异性 `rotation`；Maya `colorCorrect` 未配置参数；非 RenderMan 渲染器的原生程序纹理/工具节点；旧 `RedshiftNormalMap` 的 UV/翻转/色彩空间设置；颜色→标量首通道回退与 `smart_connect` 输出回退；权重静态为 0 且丢失控件无连接时只记批次 INFO 的 SSS 半径/缩放与 `fuzzRoughness`；转入折叠目标（`VRayMtl`）时自发光权重静态为 0 导致颜色连接被置黑/丢弃；Alpha Is Luminance 在 Redshift/RenderMan 目标及 `PxrSurface` 源导出时的跳过；以及上列两条实渲观察（`PxrSurface → RedshiftOpenPBRMaterial` 默认高光、`RedshiftOpenPBRMaterial → RedshiftMaterial` 反射与发光相互作用）。
