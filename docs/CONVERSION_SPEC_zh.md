# PBR 材质转换器 — 转换规格说明

[English](CONVERSION_SPEC.md) | **简体中文**

## 概述

通过**通用 PBR 属性格式**在 Arnold、Redshift、V-Ray 之间转换材质。  
所有映射定义在 `config/` JSON 文件中，Python 代码中零硬编码属性名。

**转换流程：**

```
源材质属性 → [源配置] → 通用格式 → [目标配置] → 目标材质属性
```

**支持的材质类型：**

| 渲染器 | 材质类型 | 命名后缀 |
|---|---|---|
| Arnold | `aiStandardSurface` | `_aiStd` |
| Arnold | `aiOpenPBRSurface` | `_aiPBR` |
| Redshift | `RedshiftMaterial` | `_rsStd` |
| Redshift | `RedshiftOpenPBRMaterial` | `_rsPBR` |
| Redshift | `RedshiftStandardMaterial` | `_rsStdMat` |
| V-Ray | `VRayMtl` | `_vray` |

---

## 一、主材质属性

### 1.1 完整映射表

列：aiOpenPBR / aiStandardSurface / RedshiftMaterial / RedshiftOpenPBRMaterial / RedshiftStandardMaterial / VRayMtl  
`-` 表示该渲染器不支持此属性。

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl |
|---|---|---|---|---|---|---|
| **baseColor** | baseColor | baseColor | diffuse_color | base_color | base_color | color |
| **baseColorWeight** | baseWeight | base | diffuse_weight | base_weight | base_color_weight | diffuseColorAmount |
| **metallic** | baseMetalness | metalness | refl_metalness | base_metalness | metalness | metalness |
| **roughness** | baseDiffuseRoughness | diffuseRoughness | diffuse_roughness | base_diffuse_roughness | diffuse_roughness | roughnessAmount |
| **specularWeight** | specularWeight | specular | refl_weight | specular_weight | refl_weight | reflectionColorAmount |
| **specularColor** | specularColor | specularColor | refl_color | specular_color | refl_color | reflectionColor |
| **specularRoughness** | specularRoughness | specularRoughness | refl_roughness | specular_roughness | refl_roughness | reflectionGlossiness * |
| **specularAnisotropy** | specularRoughnessAnisotropy | specularAnisotropy | refl_aniso | specular_roughness_anisotropy | refl_aniso | anisotropy |
| **ior** | specularIOR | specularIOR | refl_ior | specular_ior | refl_ior | refractionIOR |
| **transmissionWeight** | transmissionWeight | transmission | refr_weight | transmission_weight | refr_weight | refractionColorAmount |
| **transmissionColor** | transmissionColor | transmissionColor | refr_color | transmission_color | refr_color | refractionColor |
| **opacity** | geometryOpacity | opacity | opacity_color | geometry_opacity | opacity_color | opacityMap |
| **thinWalled** | geometryThinWalled | thinWalled | refr_thin_walled | geometry_thin_walled | refr_thin_walled | refrThinWalled |
| **subsurfaceWeight** | subsurfaceWeight | subsurface | ms_amount | subsurface_weight | ms_amount | translucencyAmount |
| **subsurfaceColor** | subsurfaceColor | subsurfaceColor | ms_color0 | subsurface_color | ms_color | translucencyColor |
| **subsurfaceRadius** | subsurfaceRadius | subsurfaceRadius | ms_radius0 | subsurface_radius | ms_radius | - |
| **subsurfaceScale** | subsurfaceRadiusScale | subsurfaceScale | ms_radius_scale | subsurface_radius_scale | ms_radius_scale | - |
| **coatWeight** | coatWeight | coat | coat_weight | coat_weight | coat_weight | coatColorAmount |
| **coatColor** | coatColor | coatColor | coat_color | coat_color | coat_color | coatColor |
| **coatRoughness** | coatRoughness | coatRoughness | coat_roughness | coat_roughness | coat_roughness | coatGlossiness * |
| **coatIor** | coatIOR | coatIOR | coat_ior | coat_ior | coat_ior | coatIor |
| **fuzzWeight** | fuzzWeight | sheen | sheen_weight | fuzz_weight | sheen_weight | sheenColorAmount |
| **fuzzColor** | fuzzColor | sheenColor | sheen_color | fuzz_color | sheen_color | sheenColor |
| **fuzzRoughness** | fuzzRoughness | sheenRoughness | sheen_roughness | fuzz_roughness | sheen_roughness | sheenGlossiness * |
| **emissionWeight** | emissionLuminance | emission | emission_weight | emission_luminance | emission_weight | - |
| **emissionColor** | emissionColor | emissionColor | emission_color | emission_color | emission_color | illumColor |

> `*` VRayMtl 的 `reflectionGlossiness` / `coatGlossiness` / `sheenGlossiness` 存的是 **glossiness**（与 roughness 互为 `1 - x`）。当源材质 `useRoughness=0`（glossiness 模式）时，转换前按 `1 - x` 反转；`useRoughness=1` 时该属性即 roughness，不反转。声明见 `config/material/VRayMtl.json` 的 `material.invert`（1.5）。`roughness`（`roughnessAmount`）是真实 roughness，不反转。

### 1.2 属性传递循环中跳过的属性

以下通用属性**不**经过主属性传递循环，由专门模块处理：

| 属性 | 处理模块 | 原因 |
|---|---|---|
| `normal_bump` | `_convert_bump_normal()` | 需要创建 bump/normal 节点或映射材质内联属性 |
| `displacementScale` | `_convert_displacement()` | 需要创建置换节点 |
| `displacementTexture` | `_convert_displacement()` | 需要创建置换节点 |

### 1.3 值传递规则

- **V-Ray 自发光**按 `illumColor = emissionColor × emissionWeight` 转换。固定权重为 0 时，即使原颜色有贴图也输出黑色。权重为 1 时保留颜色输入。其他常量直接相乘。权重由接线驱动或贴图需要缩放时，在目标侧使用 `multiplyDivide`。转回时保留实际发光效果，仅凭合成后的颜色无法还原原始颜色、独立权重或已关闭的贴图。
- **V-Ray SSS** 可转换颜色和权重。`VRayMtl` 未映射 `subsurfaceRadius` 和 `subsurfaceScale`，从 V-Ray 转出时这两项使用目标默认值。即使 SSS 关闭，转换日志也会提示这一限制。SSS 权重非零、权重有接线或未映射的半径或缩放参数有接线时，会在转换结果中记为 issue 并警告。转换器不会另外创建 FastSSS 材质。
- **纹理连接**：通过 `_smart_connect()` 迁移，先尝试直连，失败则依次回退到 `outColor`、`outAlpha`，解决类型不兼容
- **Alpha Is Luminance** 仅在材质转换成功后执行。有 SG 时，须先完成全部 SG 接线。工具按目标配置的**实际属性名**扫描目标材质所有连接，并**递归追踪上游**（穿越 CC/ramp/layeredTexture/bump 等中间节点），若发现链条中使用 `outAlpha` 输出，自动开启源纹理节点的 `alphaIsLuminance`（Redshift 跳过；opacity 透明度通道豁免，避免误开真实 alpha 贴图）。
  - 自动开启成功时，每个节点记一条 `INFO`。已开启时记 `DEBUG`。这两种情况都不计入 `issues`。开启失败时记 `WARN` 并计入 `issues`，材质转换仍算成功。
  - 修改共享 `file` 节点可能影响其他使用其 `outAlpha` 的材质。
  - Maya 2024 实测，属性关闭时，若属性被锁定或由输入连接驱动，开启会失败。工具不会解锁或断开连接。属性已开启时无需写入。仅锁定节点时，仍能开启未锁定的属性。
- **数值**：直接复制（float/int）；**非有限值**（NaN / Inf）拒写并记入 `issues`（Maya 会静默接受 NaN，导致黑斑/渲染伪影）；若目标属性为 `float3`/`double3`（如 Arnold `opacity`/`subsurfaceRadius`、V-Ray `opacityMap`、Redshift `ms_radius`），自动广播为 (v, v, v)
- **颜色值**：直接复制（tuple/list，长度 >= 3）；若目标属性为 float，自动回退取第一个通道值
- **源属性反转**：若源配置在 `material.invert` 声明某通用属性，则按 `1 - x` 反转——数值直接反转，贴图/CC 连接在连向目标插槽的边上串入 Maya `reverse` 节点（不改动源链）
- **失败分流**：**关键通道**失败（前置条件 / CC 链 / bump-normal / displacement）→ 整个材质计为失败并中止转换（`reason` + `converted=False`）；**非关键通道**失败（单个属性 / emission / alphaIsLuminance / reverse）记入 `ConversionResult.issues`（`converted` 仍 True，`summarize_results` 计入 `with_issues`）
- **各向异性符号不可映射**：`specularAnisotropy` 在 Arnold / RedshiftOpenPBR 上为无符号 `[0, 1]`，而 V-Ray / RedshiftMaterial 为 `[-1, 1]`（负值表示沿 x/u 轴拉伸）。源为负值、目标无符号时**无法一一映射**：按非关键失败处理（记入 `issues`，`converted` 仍 True），方向信息丢失；`rotation` 目前也不参与转换
- **连接链**：跨渲染器转换会原地替换任意深度的上游 CC（直连、经过中间节点或串联 CC）；中间节点留在原位，不复制中间节点或 CC，也不插入 CC 补偿/辅助节点。目标 CC 接管已连接输入或常量 RGB（回读验证），并将源 CC 的全部下游信号插槽重定向到新 CC——包括源材质、未选中但共享该 CC 的材质、中间节点以及 `outAlpha`/分量等精确输出；随后断开被替换的旧连接并保留旧 CC 节点。同渲染器转换直接复用既有 CC 链。**请先保存场景**：原地替换会改写原网络并影响未选中的共享消费者；失败材质会回滚其 CC 接线并上报回滚失败，之前成功的材质保持不变（见 3.6）

### 1.4 黑色颜色自动归零

当源材质中某颜色属性的值为 `(0, 0, 0)` 且**无纹理连接**时，自动将对应的权重属性置为 0，避免通道意外激活：

| 颜色属性 | 对应权重属性 |
|---|---|
| baseColor | baseColorWeight |
| specularColor | specularWeight |
| transmissionColor | transmissionWeight |
| subsurfaceColor | subsurfaceWeight |
| coatColor | coatWeight |
| fuzzColor | fuzzWeight |
| emissionColor | emissionWeight |

**触发条件（三个条件同时满足）：**

1. 颜色值为纯黑 `(0, 0, 0)`
2. 颜色属性无纹理连接（纯数值非贴图）
3. 对应权重值 > 0

> 例如：VRayMtl 的 `sheenColor=(0,0,0)` 但 `sheenColorAmount=1.0`，转换后目标材质的 `fuzzWeight` 会被置为 0。

此处理在属性传递之前执行，与目标渲染器无关。

> 颜色-权重配对关系定义在 `config/material/common.json` 的 `color_weight_pairs` 数组中，新增配对只需修改该 JSON，无需改 Python 代码。

### 1.5 渲染器特定前提条件

**目标材质**属性传递前自动设置：

| 渲染器 | 前提属性 | 值 |
|---|---|---|
| RedshiftMaterial | `refl_brdf` | `1` |
| RedshiftMaterial | `coat_brdf` | `1` |
| RedshiftMaterial（metallic） | `refl_fresnel_mode` | `2` |
| VRayMtl（roughness） | `useRoughness` | `1` |
| VRayMtl（默认反射） | `reflectionColor` | `[1, 1, 1]` |
| VRayMtl（subsurface） | `translucencyMode` | `6`（新版 SSS） |

> V-Ray 7 的 `sssOn` 是 **Legacy SSS** 开关（AE 里标签即 "Legacy SSS"，且默认状态下该控件被隐藏），**不是**通用 SSS 总开关：置 1 会切到旧版 SSS，此时 `translucencyAmount` 被隐藏/忽略（旧版改用 `scatterCoeff`/`thickness` 等）。因此目标侧只设 `translucencyMode = 6`（新版 SSS），`sssOn` 保持默认关闭。

**源材质**侧通过 `material.invert` 声明 glossiness→roughness 反转（见 1.3）：VRayMtl 的 `useRoughness` 决定该材质把 glossiness 属性按 glossiness 还是 roughness 解释——目标侧强制 `useRoughness=1`，源侧则按实际取值决定是否反转。

---

### 1.6 权重与通道规则

实际转换读取 `material` 下的两个可选字段。以下内容摘自 `config/material/VRayMtl.json`。

```json
{
  "fold_weight": ["emissionColor"],
  "limitations": [
    {
      "channel": "subsurface",
      "attributes": ["subsurfaceRadius", "subsurfaceScale"],
      "active_when": "subsurfaceWeight",
      "message": "Limited SSS support. Review scattering settings."
    }
  ]
}
```

`fold_weight` 填写通用颜色属性名。每项必须在 `common.json` 的 `color_weight_pairs` 中有唯一的配对权重。材质需要映射颜色，权重留空。仅将映射留空不会启用合并。

| 源材质 | 目标材质 | 转换方式 |
|---|---|---|
| 颜色和权重分开 | 合并 | 按第 1.3 节的规则计算颜色与权重的乘积 |
| 合并 | 颜色和权重分开 | 传递颜色。静态纯黑设权重为 0，非黑色或有接线时设为 1 |
| 两端表示方式相同 | 与源相同 | 直接传递已映射的输入 |

`limitations` 的每项对应一个通用通道组。用 `attributes` 列出缺少的参数，用 `active_when` 指定判断是否启用的已映射属性。只报告两端映射有差异的参数。日志包含转换方向、受影响的参数和配置中的 `message`。关闭时每批记录一次提示。启用、有驱动或即将丢失的参数有接线时，按材质警告。配置校验会指出未知引用、重复声明和相互冲突的映射。

---

## 二、凹凸/法线转换

### 2.1 转换流程

```
源 bump 节点 → [源配置] → 通用格式 {scale, input_plug, is_normal} → [目标配置] → 目标 bump 节点或材质属性
```

### 2.2 各渲染器配置

| 渲染器 | 凹凸模式 | 凹凸节点 | 法线模式 | 法线节点 | Scale 属性 | 输入属性 |
|---|---|---|---|---|---|---|
| **Arnold** | 独立节点 | `aiBump2d` | 独立节点 | `aiNormalMap` | bump: `bumpHeight` / nrm: `strength` | bump: `bumpMap` / nrm: `input` |
| **Redshift** | 独立节点 | `RedshiftBumpMap` | 同节点 | `RedshiftBumpMap` | `scale` | `input` |
| **Maya** | 独立节点 | `bump2d` | 同节点 | `bump2d` | `bumpDepth` | `bumpValue` |
| **V-Ray** | 材质内嵌 | _无_ | 材质内嵌 | _无_ | `bumpMult` | `bumpMap` |

### 2.3 模式判定

- **独立不同类型**（Arnold）：节点类型直接判定（`aiBump2d` → bump，`aiNormalMap` → normal）
- **共享类型**（Redshift `RedshiftBumpMap`、Maya `bump2d`）：通过 `inputType` / `bumpInterp` 属性值判定（0=bump，1=切线法线，2=物体法线；两种法线都算 normal）
- **材质内嵌**（V-Ray）：通过 `bumpMapType` 属性值判定（0=bump，1=切线法线，2=物体法线；两种法线都算 normal）

### 2.4 材质内嵌 ↔ 独立节点互转

- **材质内嵌 → 独立节点**：从源材质读取 `bumpMap` 输入 + `bumpMult` scale + `bumpMapType` 模式。创建目标 bump 节点，设置正确模式，连接到目标材质 `normal_bump` 属性
- **独立节点 → 材质内嵌**：读取源 bump 节点的输入 + scale + 模式。直接写入目标材质的 `bumpMap`/`bumpMult`/`bumpMapType`。旧 bump 节点保留（不删除）
- **独立节点 → 独立节点**：创建目标类型的新 bump 节点。复制 scale + 输入连接。设置模式属性。连接到目标材质

### 2.5 节点命名

新 bump/normal 节点命名：`{源节点名}_{渲染器缩写}{Bump|Nrm}`

- `bump_Material` → Redshift bump → `bump_Material_rsBump`
- `nrm_Material` → Arnold normal → `nrm_Material_aiNrm`

### 2.6 跨渲染器 Bump 识别

转换通过只读采集逻辑读取 bump/normal 输入，按实际连接的节点类型选择配置，共用同一节点类型时再按当前模式区分凹凸和法线。采集器可识别**所有**渲染器的 bump/normal 节点，不限于源材质类型。连接在 Arnold 材质上的 Maya `bump2d` 节点会被正确识别，并用 Maya 配置读取属性。

### 2.7 Redshift 旧 Normal Map (Legacy) 兼容

除 `RedshiftBumpMap` 外，Redshift 还有一个已弃用的 `RedshiftNormalMap`（贴图路径内嵌在 `tex0`，输出为 `outDisplacementVector`），由 `config/bumpNormal.json` 的 `redshift.normal.extra_nodes` 声明：

- 识别为 normal 模式（带内嵌路径的映射直接判 normal）
- 采集时把内嵌路径物化：复用旧节点已连的 `place2dTexture`（无则新建 `p2d_{节点名}`），补建 `file` 节点（`tex_{节点名}`，`fileTextureName = tex0`），以 `file.<file_source>` 作为通用 `input_plug`；下游转换逻辑不变
- 同渲染器复用按源节点实际类型取 `output`（旧节点用 `outDisplacementVector`）重连
- 不搬运 `repeats`/`wrap`/`uvSet`/`flipY`/`unbiasedNormalMap`，不设置色彩空间；`tex0` 为空时不建节点、按跳过处理
- **关键物化失败**（建 `file`、写 `fileTextureName`、`place2dTexture → file` 连接失败）→ 记 ERROR 并使整个转换计为失败（不静默跳过）；失败时新建的节点保留在场景

---

<a id="cc"></a>

## 三、颜色校正转换

### 3.1 转换流程

新增节点请看[配置指南](CONFIG_GUIDE_zh.md#cc-setup)，误差和输入限制见[三端色卡测试](#cc-results)。

工具读取源 CC 的节点类型、模式和参数，换算成下表中的通用值，再选择一个能表达最多参数的目标模式。多个模式同样合适时，按配置里的顺序选。同一源 CC 跨通道共享时复用同一个目标 CC，同一批次内跨材质共享的源 CC 只转换一次；每个源 CC 只创建一个原生目标 CC，不插入辅助或补偿节点；跨渲染器原地替换会改写原网络（见 3.6）。

| 通用参数 | 含义 | 不改变颜色的值 |
|---|---|---|
| `gain` | RGB 亮度倍率，多项相乘 | (1, 1, 1) |
| `offset` | RGB 加法偏移，多项相加 | (0, 0, 0) |
| `gamma` | 调整明暗曲线 | 1 |
| `contrast` | 调整对比度 | 1 |
| `contrast_pivot` | 调对比度时保持不动的灰度 | 无统一默认值 |
| `saturation` | 饱和度倍率 | 1 |
| `hue` | 色相偏移，单位为度 | 0° |

通用值和面板数值可能不同。例如 Redshift 的对比度中性值是 0.5。V-Ray 的饱和度中性值是 0。即使数值换算后相同，两端算法也可能产生不同颜色。

```
模式/开关读取 → 原始值/驱动/读取状态 → 通用参数 → 算法与能力匹配 → 目标模式与编码 → 按序写入并回读 → 接线与问题汇总
```

- 源节点按配置 `node_type` 与模式开关精确匹配唯一模式；无匹配、歧义、读取失败或被驱动的开关均报告为模式未知，不猜测默认模式。
- 参数读写失败、缺失或被驱动，以及形状/非有限值、越界、不可表达、`writable: false` 的未确认操作，均逐项报告 issue；`accepts` 限定支持值域与跨参数组合（如实测 Redshift updated 的 S∈[0,1]、Gamma∈{1.5,2} 且 Level∈{1,1.25,2}），范围外/未验证组合记 `out_of_scope`/`unsupported_combination` 并保留可表示参数及接线。已知负参数（如 Level<0、S<0、gamma≤0）同样报告；不扫描贴图，未知纹理像素按非负假设处理。
- 目标模式按 `target_modes` 顺序选择：完整覆盖所有非中性参数优先；否则选择可表示参数最多的模式，平手取靠前。算法族必须相同且非 `unknown`，线性对比度需 pivot 与目标 `fixed_pivot` 匹配或目标可写 `contrast_pivot`；当前不写入近似规则，不插入补偿节点，不重排组合顺序；同一原生目标 CC 上的 `derived` 输出（`constant`/`power`）与主映射一起编码，仍只有一条 `gain` 路径；`target_only` 映射只在目标编码使用，源侧跳过（不把 V-Ray Advanced Contrast 等目标专用映射误读为源 Gamma）。
- 写出顺序：创建目标节点 → 按 `when` 顺序写目标模式开关并回读验证（失败为 critical，阻止 SG 提交）→ 按 `params` 顺序写可表示的非中性参数及其 `derived` 输出（同一通用参数多个映射时先将其他路径写成原始中性值，再写选中编码；被其他映射 `derived` 占用的重复属性不重复写）→ 回读并按 float32 容差核对与范围检查（普通失败记 WARN `issues`，不放弃可用接线）→ 暂存并校验目标 CC 输入（已连接输入或常量 RGB）→ 将源 CC 的全部下游信号插槽重定向到替换节点，并断开被替换的旧连接（含旧 CC 输入），保留中间节点与旧 CC → 连接目标材质通道。材质失败时回滚该材质的 CC 边改动并上报回滚失败。
- CC 输入传递：源 CC 配置输入有上游连接时，将该上游接到目标 CC 的配置输入；无上游时读取源常量输入 RGB，写入目标 CC 配置输入并回读验证。输入连接查询仅查询入向连接，并区分查询失败与未连接。输入查询、常量读取、目标写入与回读验证失败均为 critical，会上报并阻止 SG 提交；失败的目标 CC 不会进入复用缓存。
- 问题按 `(源 CC 节点, 目标渲染器, 参数或开关, 原因码)` 在单个材质内去重；`begin_material()` 清空材质级问题状态但保留批次复用缓存，`reset()`/`end_batch()` 清空复用与问题缓存。批次内共享源 CC 只转换一次，其替换节点在后续材质中复用。消息包含节点、参数/开关、原始值、尝试值与原因，不从日志反解析。

### 3.2 各渲染器配置与可写范围

源端可识别的模式不一定能作为目标。Redshift 作为目标时只创建 `default` 模式，因此下述降饱和度和 Gamma 规则只适用于从 Redshift `updated` 转出。

| 渲染器 | CC 节点类型 | 输入属性 | 输出属性 | 可写范围 |
|---|---|---|---|---|
| **Maya** | `colorCorrect` | `inColor` | `outColor` | 全部映射仅检测/报告（`writable: false`） |
| **Arnold** | `aiColorCorrect` | `input` | `outColor` | 全部已确认映射可写；Gamma 受 `accepts` 实测范围/组合限制，Saturation 限 [0,1]（降饱和度）；Hue 周期 1 圈、无硬范围 |
| **Redshift** | `RedshiftColorCorrection` | `input` | `outColor` | `level`（gain，非负倍率）可写；`default` 模式 gamma/contrast/saturation/hue 仅检测/报告；`updated` 额外支持 `saturation`（S∈[0,1]→Arnold）与 `gamma`（实测 g∈{1.5,2}、L∈{1,1.25,2}），contrast/hue 仍仅检测/报告 |
| **V-Ray** | `VRayColorCorrection` | `texture_map` | `outColor` | `standard` 全部可写；`advanced_gain` 支持 `gain`/`offset` 以及受保护 Gamma 组合（`adv_contrast=g`、`adv_base=1`、`adv_brightness=L**g`），contrast 仍为近似幂函数仅报告，不启用无关幂对比度；saturation/hue 未确认仅报告（V-Ray Advanced saturation 原生 0 为中性，非零含 +1 仅报告）；`advanced_fstops` 仅源侧解码；Printer Lights 模式不支持 |

- **降饱和度**：Saturation `S ∈ [0, 1]`（含 0 和中性 1）与标量 Level 一起转 Arnold `saturation`，Level 仍写 `multiply`（`exposure=0`）。S > 1、负饱和度为不支持范围。
- **Gamma**：只支持实测 `Gamma ∈ {1.5, 2}` 且 `Level ∈ {1, 1.25, 2}`，包含中性 Level 1。
  - Arnold：写 `gamma = g`、`multiply = L`、`exposure = 0`（Arnold 先 Gamma 后倍率）。
  - V-Ray Advanced Gain：写 `adv_contrast = g`、`adv_base = 1`、`adv_brightness = L ** g`，不再重复写普通增益；中性 Level 1 时 `adv_brightness = 1`。
- **不支持项**：Saturation 到 V-Ray、S > 1、S < 0、Level < 0、实测范围外的 Gamma 或 Level、Gamma 与 Saturation 同时非中性（Arnold）、非中性对比度，以及未验证模式，均记 WARN `issues`，并保留其他可表示参数及接线。Arnold 写入不支持组合中的可表示项（如 Saturation + Level），V-Ray 对 Saturation 报告并保留 Gamma/Level。
- **非负假设**：转换不读取或扫描贴图图像，对未知纹理像素假设非负。已知负参数值（如 Level < 0、S < 0、gamma ≤ 0）会报告 WARN；负像素输入不在此映射保证范围内。

**例子**　源 `updated` 节点 Level 2、Saturation 0.7：Arnold 写 `multiply=2`、`saturation=0.7`，无警告；V-Ray 写 `adv_brightness=2`，对 Saturation 给出 WARN。源 Gamma 1.5、Level 1.25：Arnold 写 `gamma=1.5`、`multiply=1.25`；V-Ray 写 `adv_contrast=1.5`、`adv_base=1`、`adv_brightness=1.25**1.5`。

#### 日志与失败处理

| 情况 | 结果 |
|---|---|
| 受支持转换成功或参数为中性值 | 记 DEBUG，不计问题，不弹 WARN。 |
| 范围外/未验证值或组合、已声明的参数无法表达、受连接驱动或读写失败 | 记 WARN 和 `issues`，保留其他可用参数及接线。成功材质计入 `with_issues`。 |
| 必需的目标模式设置或回读失败、建节点、关键接线或 CC 输入查询/读取/写入/验证失败 | 记 ERROR，材质转换失败，不提交新的着色组（SG）接线；该材质已改写的 CC 边回滚，回滚失败记入 `rollback_failures`/`reason`。 |

V-Ray 的 Gamma、Base 和增益一起校验。若 Base 已锁定但未受驱动、回读值也正确，保留警告并继续。组合写入失败时尝试恢复普通亮度，无法确认恢复成功则阻止提交。

完全未在配置中声明的属性不会自动上报。跨渲染器转换会原地替换源 CC（含经过中间节点或串联的链路），重定向全部下游信号插槽并断开旧链接；中间节点与旧 CC 保留，不复制节点，也不插入补偿节点（见 3.6）。配置中的 `writable: false` 只检测、不写入；`accepts` 限定支持值/范围与组合，`derived` 在同一目标 CC 上写出派生属性；验证依据只写在文档里。

### 3.3 Hue 周期、中心与范围

通用 Hue 是**有符号角度**，通用周期固定 360°，`common.json` 不再声明 Hue 周期；原始属性的每圈单位数（`period`）、中性原始值（`center`）与硬范围（`range`，可为空端点）在各自的 Hue 映射中声明：

CC 映射的原生 Maya 属性类型与通用参数类型由 `encoding` 经同一份共享表推导（例如 `broadcast_float` 原生为标量、通用为 RGB `gain`）。参数映射与 `derived` 输出不写 `type`，出现该旧字段会按未知字段报错；`common.json` 参数项保留 `type`、`neutral`、`combine`。未登记编码和已移除字段会在加载任何 CC 配置之前被拒绝。

| 渲染器 | 属性 | `period`（每圈原始单位） | `center`（中性原始值） | 硬范围 |
|---|---|---|---|---|
| **Maya** | `colorCorrect.hueShift` | 360 | 0 | `[0, +∞)`（软上限 360 不当作硬边界） |
| **Arnold** | `aiColorCorrect.hueShift` | 1 | 0 | 无硬范围（软范围 `[-1, 1]` 不限制写入） |
| **Redshift** | `RedshiftColorCorrection.hue` | 360 | 0 | `[0, 360]` |
| **V-Ray** | `hue_shift` | 360 | 0 | `[-180, 180]` |

解码：`度 = (raw - center) × 360 / period`。编码：`raw = center + 度 × period / 360`，再加减整数个目标周期，在目标硬范围内选择最接近中性（`center`）的代表值；无硬范围时保留换算值；范围内无代表值则报告不可表示且不写入。

以下只演示单位换算。当前 Redshift Hue 仅检测，不会写入目标。Redshift `hue=90` → Arnold `hueShift=0.25`、V-Ray `hue_shift=90`；Redshift `hue=270` → Arnold `hueShift=0.75`、V-Ray `hue_shift=-90`（取最接近中性 0 的代表值）。

### 3.4 CC 上游检测

两种检测策略：

1. **直连检测**：材质属性直接连接到 CC 节点时立即识别
2. **上游搜索**（`listHistory()` 与上游连接遍历）：扫描任意深度的上游历史，包括中间节点（layeredTexture、ramp、multiplyDivide 等）与串联 CC；识别到的 CC 均原地替换（见 3.6）

### 3.5 多通道共用去重

如果同一个源 CC 节点驱动多个材质通道（无论直连还是经过中间节点，如 baseColor + subsurfaceColor），转换器仅创建**一个**目标 CC 节点并在所有通道与下游消费者中复用。同一批次内多个材质共享的源 CC 只转换一次，替换节点在批次剩余材质中复用。

### 3.6 原地替换与共享连接

跨渲染器转换会原地替换每个上游 CC 节点，不受链路深度或共享范围限制。中间节点（layeredTexture、ramp、multiplyDivide 等）与旧 CC 节点保留在场景中；不复制中间节点或 CC，也不插入 CC 补偿/辅助节点。

每个被替换的 CC：

1. 保留参数行为（模式选择、编码、按序写入/回读、WARN issues），并转移输入：有上游连接时连接该上游，无上游时复制常量 RGB 并回读验证。
2. 将旧 CC 的全部下游信号插槽重定向到替换节点，尽量保持原输出插槽（包括源材质、未选中但共享该 CC 的材质、中间节点、下游分支以及 `outAlpha`/分量等精确输出）。
3. 断开被替换的旧连接（含旧 CC 输入），保留旧 CC 节点。

串联 CC 按原顺序逐级替换；中间节点留在原位。同渲染器转换直接复用既有 CC 链。

> **警告：转换前请先保存场景。** 原地替换会改写原网络，并影响共享该 CC 的未选中材质。整批转换位于单个 Maya Undo chunk 中；若某材质在改写 CC 边后失败，仅回滚该材质的 CC 接线并将回滚失败记入 `ConversionResult.rollback_failures` 与 `reason`，之前成功的材质保持不变。

### 3.7 节点命名

新 CC 节点命名：`{源CC名}_{渲染器缩写}`

- `cc_test_color` → Redshift → `cc_test_color_rs`
- `CC_sofa_sss` → Arnold → `CC_sofa_sss_ai`

### 3.8 目标渲染器无 CC 支持

如果目标渲染器无 CC 节点配置，跳过 CC 转换：直连 CC 的原始输入直接连接到目标材质属性；间接链没有可重定向的目标 CC，报告为不支持并保持未接线，源网络不变。

### 3.9 历史实景复验（启用新映射前）

2026-12-17，Maya 2024。两个目标分别从原始场景开始，10 个引用文件和原文件的哈希均未改变。仅测试 RedshiftMaterial，排除 8 个 RedshiftStandardMaterial。

| 检查项 | Arnold aiOpenPBRSurface | V-Ray VRayMtl |
|---|---:|---:|
| 材质和 SG 接线成功 | 203/203 | 203/203 |
| CC 有效倍率回读正确 | 49/49 | 49/49 |
| 转换失败 | 0 | 0 |
| 有提示的材质 | 46 | 41 |

共识别 53 个源 CC，49 个用于本轮转换。Arnold 原有 49 个倍率误映射、V-Ray 原有 37 个亮度越界问题均已解决。这里验证的是参数和连接，不能据此判断整张画面一致。本轮当时有 38 个材质涉及暂不转换的参数，其中 36 个是饱和度、1 个是对比度、1 个是 Gamma；新范围已覆盖其中可测的 Saturation 0.7 与 Gamma 1.5 / Level 1.25 组合，新映射需用自动化测试和实际场景复验。

另外，工具在内存中开启了部分源贴图的 Alpha Is Luminance，Arnold 涉及 9 个节点、8 个材质，V-Ray 涉及 3 个节点、3 个材质。共享这些贴图的其他连接也可能受影响。

两端的亮度参考测试各通过 4 组。Arnold 参考场景需关闭降噪等后处理。实景预览中 Arnold 出现洋红轮廓，V-Ray 接近全黑，未通过外观验收。

<a id="cc-results"></a>

### 3.10 三端色卡测试

**验收标准为线性 RGB 绝对误差不超过 0.05（含 0.05）。** 对 24 个 ACEScg ColorChecker 2014 色块分别取中心区域平均 RGB，与 Redshift 2027.1.0 的 updated 模式逐通道比较。下表列出 72 个差值中最大的绝对值，按未舍入的数值判断。这个标准用于颜色映射，不放宽节点接线检查。

| Redshift 输入 | Arnold 候选与最大误差 | V-Ray 候选与最大误差 |
|---|---|---|
| 饱和度 0.7，Level 2 | Saturation 0.7、Multiply 2，**0.00580 通过** | Advanced Gain 2、Saturation −0.3，**0.18616 超差** |
| 对比度 0.1 | Contrast 0.2、中心 0.5，**0.21662 超差** | Standard Contrast 0.2，**0.21662 超差** |
| Gamma 1.5，Level 1.25 | Gamma 1.5、Multiply 1.25，**0.00316 通过** | Advanced Contrast 1.5、Base 1、Gain 为 1.25 的 1.5 次方，**0.00316 通过** |

直通时两端与 Redshift 的最大差异都小于 0.00005。Redshift 默认 CC 相对直通也有约 0.00293 的偏差，表中没有扣除它。V-Ray 只写 1.25 倍亮度、跳过 Gamma 时误差约 0.18556。

**差异在哪里？** 输入 (0.125, 0.25, 0.75) 完全去饱和时，Redshift 和 Arnold 输出约 0.75 灰，V-Ray 的中点算法输出 0.4375 灰。Redshift 对比度 0.1 会保持黑白端点，却把 0.25 灰提高到约 0.45。固定斜率的直线无法同时满足这些条件。

#### 哪些输入需要特别注意

合成板另外测试了 30 个输入。下面仍是最大通道绝对误差。对比度行采用重新拟合的直线（中心 0.5、斜率约 0.784），其余行与色卡测试采用相同组合。

| 候选 | 常规 0–1（23 个） | HDR（5 个） | 含负分量（2 个） |
|---|---:|---:|---:|
| Arnold 饱和度 | 0.00053 | 0.00075 | 0.56016 |
| V-Ray 饱和度 | 0.30016 | 1.05000 | 0.64016 |
| Arnold / V-Ray 线性对比度 | 0.16896 | 2.81790 | 0.47716 / 0.32047 |
| Arnold Gamma | 0.00043 | 0.00076 | 0.67751 |
| V-Ray Gamma | 0.00043 | 0.00076 | 0.42751 |

**范围依据**　Arnold 饱和度 1.5 在常规色块上最大误差达 0.30，因此只启用 S ∈ [0, 1] 的降饱和度。V-Ray 饱和度和两端对比度继续提示。含负分量时默认 CC 就可能改变颜色，且各渲染器对负值处理不同；未知贴图像素按非负假设处理，不扫描图像。

**为什么有这些限制？** 在本轮样本中，Redshift updated 模式先取输入绝对值，再做 Gamma 或饱和度调整，最后乘 Level。Gamma 单项组合符合 `Level × |x|^(1/Gamma)`；Arnold 的 Gamma 在倍率之前，V-Ray 用 Advanced Contrast 与 Base 1 表达同一路径，V-Ray Gain 写 `Level**Gamma`。Arnold 和 V-Ray 没有相同的负值处理。V-Ray 的 Gamma 占用 Advanced Contrast，不能再同时表达另一项对比度操作；也不启用无关的幂对比度写入。

**对比度后续方案**　若允许辅助节点，可再测试分段曲线。对 0–1 输入 x、对比度 c，取 t = 2 × min(x, 1 − x)，计算 z = 0.5 × t / (t + c / (1 − c) × (1 − t))。x ≤ 0.5 时输出 z，否则输出 1 − z。c 取 0.1、0.25 和 0.75 时，84 个灰阶样本的拟合误差不超过 0.00054。尚未验证辅助节点实现，不能直接外推到 HDR 或端点参数。当前实现不插入辅助节点。

配置见 [colorCorrection 目录](../config/colorCorrection/)。公共参数放在 `common.json`，每种节点一个文件。映射可用 `accepts` 限定值域/组合，用 `derived` 在同一原生 CC 上写出派生属性（如常量 Base 和 `Level**Gamma`），不包含证据元数据。修改映射后运行[自动化测试](../tests/README.md)，如有本地归档，再用参考渲染脚本 `opencode/cc_lab/p7_reference_render.py` 复核亮度。 新节点接入步骤见[配置指南](CONFIG_GUIDE_zh.md#cc-setup)。

---

## 四、置换转换

### 4.1 转换流程

```
源 SG.displacementShader → 通过源配置读取纹理 + scale → 创建目标置换节点或原生 displacementShader → 连接到 SG
```

### 4.2 各渲染器配置

| 渲染器 | 置换节点类型 | 纹理属性 | Scale 属性 | 输出属性 |
|---|---|---|---|---|
| **Arnold** | 原生 `displacementShader` | `displacement` | `scale` | `displacement` |
| **Redshift** | `RedshiftDisplacement` | `texMap` | `scale` | `out` |
| **V-Ray** | 原生 `displacementShader` | `displacement` | `scale` | `displacement` |

### 4.3 转换规则

| 源 | 目标 | 行为 |
|---|---|---|
| Arnold | V-Ray | **跳过** — 双方共用原生 `displacementShader`（节点不变） |
| V-Ray | Arnold | **跳过** — 双方共用原生 `displacementShader` |
| 任意 | Redshift | 创建 `RedshiftDisplacement` 节点，连接到 SG |
| Redshift | Arnold | 读取 `RedshiftDisplacement` 的 texMap + scale，创建原生 `displacementShader`，连接到 SG |
| Redshift | V-Ray | 读取 `RedshiftDisplacement` 的 texMap + scale，创建原生 `displacementShader`，连接到 SG |

### 4.4 输出属性适配

不同置换节点使用不同输出属性名。转换器按优先级尝试连接：

1. `outDisplacement`（Arnold displacementShader）
2. `out`（RedshiftDisplacement）
3. `outColor`（回退）

### 4.5 节点命名

新置换节点命名：`{源材质名}_{渲染器缩写}Disp`

- `M_sofa` → Redshift → `M_sofa_rsDisp`
- `M_sofa` → Arnold/V-Ray → `M_sofa_aiDisp` / `M_sofa_vrayDisp`

Arnold ↔ V-Ray 互转时不创建置换节点（跳过）。

### 4.6 多 ShadingEngine 置换

置换挂在 **shadingEngine** 上而不是材质上。当一个材质同时驱动多个 SG 时，转换现在**按 SG 逐一执行**：转换器枚举源材质驱动的全部 `shadingEngine` 并分别转换其置换。共享同一份源置换（相同纹理插头 + scale）的 SG 复用同一个目标置换节点；各自独立置换的 SG 分别获得转换后的节点。

---

## 五、节点创建与 Hypershade 注册

所有节点类型均使用 `cmds.shadingNode()` 创建，确保自动注册到 Hypershade：

| 节点类型 | shadingNode 模式 |
|---|---|
| 材质 | `asShader=True` |
| 凹凸/法线 | `asUtility=True` |
| 颜色校正 | `asUtility=True` |
| 置换 | `asUtility=True` |

---

## 六、旧节点处理

转换后的**材质**、**凹凸/法线节点**、**颜色校正节点**、**置换节点**均**保留在场景中**并断开与 shadingEngine 的连接，**不会删除**，便于手动对比或回滚。

---

## 七、纹理连接兼容性

所有纹理连接均通过 `_smart_connect()` 处理，按顺序尝试三种连接方式：

1. **直连**：`cmds.connectAttr(src_plug, dst_plug, force=True)`
2. **outColor**：`src_node.outColor → dst_plug`（解决 float → color 类型不兼容）
3. **outAlpha**：`src_node.outAlpha → dst_plug`（解决 alpha → float 类型不兼容）

---

## 八、批量转换

UI 支持同时批量转换多个材质：

1. 在 Hypershade 中选中材质或在视口中选中物体
2. 工具自动识别每个材质的渲染器类型
3. 已是目标类型的材质自动跳过
4. 其余材质依次转换
5. 转换完成后自动选中新创建的材质

**结果语义**（见 `material_convert/core/conversion/results.py`）：每个材质产出一个 `ConversionResult`
（`created` / `converted` / `wired` / `total_sgs` / `skipped` / `reason` / `sg_failures` / `restored` / `wired_before_rollback` / `rollback_failures`）。
**所有** SG 接线均失败的转换计为失败（而非静默成功）——因为场景仍在使用旧材质。
**SG 接线快照不完整**（任一槽读取失败）时，在改接**之前**即中止：`reason` 设为
`failed to snapshot shading engine wiring`、不可读槽记入 `sg_failures`。原 SG 接线和贴图的亮度设置保持不变，新材质保留在场景中，结果计入 `unwired`
（已创建但未接线）。因提交是事务性的（任一失败即回滚），`wired` 只可能是 `0` 或 `total_sgs`；
`partial_wired` 为保留能力、当前不可达，回滚前的成功接线数由 `wired_before_rollback` 上报。
`convert_all(..., on_progress=...)` 会在批量过程中逐材质向 UI 汇报进度，
界面在批次运行期间实时刷新进度条，而不是等全部完成后一次性拨动。
每个材质的 CC 边改写同样按材质事务处理：材质失败或 SG 提交失败时，恢复该材质重定向过的边与旧 CC 输入，回滚失败写入 `rollback_failures` 与 `reason`；同一批次中之前成功的材质保留转换结果。整批转换包裹在单个 Undo chunk 中。

---
