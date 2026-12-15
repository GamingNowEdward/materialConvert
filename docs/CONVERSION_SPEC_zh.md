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

## 转换预检与日志定位

**Preview Conversion** 只读取场景，不加载插件、不创建节点、不改变选择，也不创建撤销块。**Convert Selected** 在执行前逐项复核所选材质。仍可通过 **Convert All Materials** 直接转换。

| 预检状态 | 日志级别 | 转换方式 |
|---|---|---|
| Ready | INFO | 默认勾选 |
| Warning | WARN | 查看风险后手动勾选 |
| Blocked | ERROR | 修复问题后重新预检 |
| Skipped | SKIP | 已是目标材质类型 |

每次预检由核心模块向 `DryRun` 来源写入一条开始记录和一条汇总。每个材质只统计一次，状态记录包含首个问题。其余问题逐条记录，各自保留严重级别和关联节点。汇总分别统计各状态的材质数和问题数。

**View in Log** 同时匹配预检批次 `run_id` 和材质名 `material`，多次预检同一材质也能定位到对应批次。历史记录沿用当前会话的日志容量限制。只有主动从右键菜单选择节点时，才会改变 Maya 中的选择。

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
- **V-Ray SSS** 可转换颜色和权重。`VRayMtl` 未映射 `subsurfaceRadius` 和 `subsurfaceScale`，从 V-Ray 转出时这两项使用目标默认值。即使 SSS 关闭，预检和转换日志也会提示这一限制。SSS 权重非零、权重有接线或未映射的半径或缩放参数有接线时，日志会标出对应材质并警告。转换器不会另外创建 FastSSS 材质。
- **纹理连接**：通过 `_smart_connect()` 迁移，先尝试直连，失败则依次回退到 `outColor`、`outAlpha`，解决类型不兼容
- **Alpha Is Luminance** 仅在材质转换成功后执行。有 SG 时，须先完成全部 SG 接线。工具按目标配置的**实际属性名**扫描目标材质所有连接，并**递归追踪上游**（穿越 CC/ramp/layeredTexture/bump 等中间节点），若发现链条中使用 `outAlpha` 输出，自动开启源纹理节点的 `alphaIsLuminance`（Redshift 跳过；opacity 透明度通道豁免，避免误开真实 alpha 贴图）。**非 opacity 通道**命中时会在结果 `issues` 中记录一条提示（开启会改变贴图语义，必须让用户可见）
- **数值**：直接复制（float/int）；**非有限值**（NaN / Inf）拒写并记入 `issues`（Maya 会静默接受 NaN，导致黑斑/渲染伪影）；若目标属性为 `float3`/`double3`（如 Arnold `opacity`/`subsurfaceRadius`、V-Ray `opacityMap`、Redshift `ms_radius`），自动广播为 (v, v, v)
- **颜色值**：直接复制（tuple/list，长度 >= 3）；若目标属性为 float，自动回退取第一个通道值
- **源属性反转**：若源配置在 `material.invert` 声明某通用属性，则按 `1 - x` 反转——数值直接反转，贴图/CC 连接在连向目标插槽的边上串入 Maya `reverse` 节点（不改动源链）
- **失败分流**：**关键通道**失败（前置条件 / CC 链 / bump-normal / displacement）→ 整个材质计为失败并中止转换（`reason` + `converted=False`）；**非关键通道**失败（单个属性 / emission / alphaIsLuminance / reverse）记入 `ConversionResult.issues`（`converted` 仍 True，`summarize_results` 计入 `with_issues`）
- **各向异性符号不可映射**：`specularAnisotropy` 在 Arnold / RedshiftOpenPBR 上为无符号 `[0, 1]`，而 V-Ray / RedshiftMaterial 为 `[-1, 1]`（负值表示沿 x/u 轴拉伸）。源为负值、目标无符号时**无法一一映射**：按非关键失败处理（记入 `issues`，`converted` 仍 True），方向信息丢失；`rotation` 目前也不参与转换
- **连接链**：如果源属性连接来自 CC 节点，CC 节点会被转换并重新连接；中间节点（ramp、layeredTexture、multiplyDivide 等）保留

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

预检和实际转换共用 `material` 下的两个可选字段。以下内容摘自 `config/material/VRayMtl.json`。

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

预检与转换共用只读采集逻辑，按实际连接的节点类型选择配置，共用同一节点类型时再按当前模式区分凹凸和法线。强度会写入预检快照，包括零值。若强度无法读取，预检会记录 `normal_scale_unreadable` 警告并关联源节点。若执行前强度变化或变得不可读，请检查被跳过的材质并重新预检。

转换器可识别**所有**渲染器的 bump/normal 节点，不限于源材质类型。连接在 Arnold 材质上的 Maya `bump2d` 节点会被正确识别，并用 Maya 配置读取属性。

### 2.7 Redshift 旧 Normal Map (Legacy) 兼容

除 `RedshiftBumpMap` 外，Redshift 还有一个已弃用的 `RedshiftNormalMap`（贴图路径内嵌在 `tex0`，输出为 `outDisplacementVector`），由 `config/bumpNormal.json` 的 `redshift.normal.extra_nodes` 声明：

- 识别为 normal 模式（带内嵌路径的映射直接判 normal）
- 采集时把内嵌路径物化：复用旧节点已连的 `place2dTexture`（无则新建 `p2d_{节点名}`），补建 `file` 节点（`tex_{节点名}`，`fileTextureName = tex0`），以 `file.<file_source>` 作为通用 `input_plug`；下游转换逻辑不变
- 同渲染器复用按源节点实际类型取 `output`（旧节点用 `outDisplacementVector`）重连
- 不搬运 `repeats`/`wrap`/`uvSet`/`flipY`/`unbiasedNormalMap`，不设置色彩空间；`tex0` 为空时不建节点、按跳过处理
- **关键物化失败**（建 `file`、写 `fileTextureName`、`place2dTexture → file` 连接失败）→ 记 ERROR 并使整个转换计为失败（不静默跳过）；失败时新建的节点保留在场景

---

## 三、颜色校正转换

### 3.1 转换流程

```
源 CC 节点 → [源配置] → 通用格式 {gamma, contrast, gain, hue, saturation} → [目标配置] → 目标 CC 节点
```

### 3.2 各渲染器配置

| 渲染器 | CC 节点类型 | 输入属性 | 输出属性 | Hue 属性 | Hue 范围 |
|---|---|---|---|---|---|
| **Maya** | `colorCorrect` | `inColor` | `outColor` | `hueShift` | [0, 360] |
| **Arnold** | `aiColorCorrect` | `input` | `outColor` | `hueShift` | [-1, 1] |
| **Redshift** | `RedshiftColorCorrection` | `input` | `outColor` | `hue` | [0, 360] |
| **V-Ray** | `VRayColorCorrection` | `texture_map` | `outColor` | `hue_shift` | [-180, 180] |

### 3.3 Hue 归一化

所有 hue 值统一转换为**通用偏移角 [-180, 180]**(`0` = 无变化),基于各渲染器的中性点(`config/colorCorrection.json` 中的 `hue_center`)：

| 渲染器 | 属性 | 范围 | 中性点（无变化） | → 通用偏移角 |
|---|---|---|---|---|
| **Maya** | `colorCorrect.hueShift` | [0, 360] | 180 | `v - 180` |
| **Arnold** | `aiColorCorrect.hueShift` | [-1, 1] | 0（偏移型） | `v * 180` |
| **Redshift** | `ColorCorrection.hue` | [0, 360] | 0 | `v`（折回 [-180, 180]） |
| **V-Ray** | `hue_shift` | [-180, 180] | 0（偏移型） | `v` |

通用偏移角 → 目标值：

| 目标 | 换算 |
|---|---|
| Maya | `(offset + 180) % 360` |
| Arnold | `offset / 180` |
| Redshift | `offset % 360` |
| V-Ray | `offset` |

示例：Redshift `hue=0`（无变化）→ Arnold `hueShift=0`；Redshift `hue=90` → Arnold `hueShift=0.5`；Redshift `hue=270` → Arnold `hueShift=-0.5`。

### 3.4 CC 上游检测

两种检测策略：

1. **直连检测**：材质属性直接连接到 CC 节点时立即识别
2. **上游搜索**（`listHistory()`）：材质属性连接了中间节点（layeredTexture、ramp、multiplyDivide 等）时，扫描整条上游历史寻找 CC 节点

### 3.5 多通道共用去重

如果同一个源 CC 节点驱动多个材质通道（如 baseColor + subsurfaceColor），转换器仅创建**一个**目标 CC 节点并连接到所有下游中间节点，不会重复创建。

### 3.6 连接链保留

转换按源 CC 与材质属性之间的拓扑分流，**源网络永不被改写**：

| 拓扑 | 结构 | 处理 |
|---|---|---|
| `direct` | `file → CC → 材质` | 新 CC **始终单独连接目标材质属性**（不依赖 CC 的既有下游列表）；新 CC 的其它非材质下游一并改接，源材质改接回原 CC。若源链用 `outAlpha` 驱动标量通道，新 CC 优先使用同一输出插槽并经 `smart_connect` 回退 |
| `single_hop` | `file → CC → layeredTexture/ramp → 材质` | **复制**中间节点（仅一层），新 CC 接入副本、副本输出接目标材质；源中间节点与其参数完全不动 |
| `unsupported` | 两级及以上中间链、或无法定位 CC 的输入槽 | 不创建目标 CC、不改写任何源连接，记入结果 `issues`（显式限制） |

`single_hop` 的复制只重建"新 CC → 副本"这一段输入连接，副本的其它图层参数（`inputs[*].color`、`blendMode` 等）随节点一起复制：

```
file → 原CC → layeredTexture → 源材质        （保持原样）
file → 新CC → layeredTexture_conv → 目标材质
```

无中间节点（CC 直连材质）时，**新 CC 始终单独连接目标材质属性**（不依赖源 CC 的既有下游列表）；源 CC 若还有其它非材质下游，它们一并改接到新 CC，源材质属性改接回原 CC。若源链用 `outAlpha` 驱动标量通道，新 CC 优先使用同一输出插槽并经 `smart_connect` 回退。

> 早期版本在共享中间节点的场景下会把源材质属性直接接回原 CC（绕过 layeredTexture），导致源材质丢失中间处理。该行为已移除。

### 3.7 节点命名

新 CC 节点命名：`{源CC名}_{渲染器缩写}`

- `cc_test_color` → Redshift → `cc_test_color_rs`
- `CC_sofa_sss` → Arnold → `CC_sofa_sss_ai`

### 3.8 目标渲染器无 CC 支持

如果目标渲染器无 CC 节点配置，跳过 CC 转换，纹理直接连接到目标材质属性。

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

**结果语义**（见 `material_convert/core/results.py`）：每个材质产出一个 `ConversionResult`
（`created` / `converted` / `wired` / `total_sgs` / `skipped` / `reason`）。
**所有** SG 接线均失败的转换计为失败（而非静默成功）——因为场景仍在使用旧材质。
**SG 接线快照不完整**（任一槽读取失败）时，在改接**之前**即中止：`reason` 设为
`failed to snapshot shading engine wiring`、不可读槽记入 `sg_failures`。原 SG 接线和贴图的亮度设置保持不变，新材质保留在场景中，结果计入 `unwired`
（已创建但未接线）。因提交是事务性的（任一失败即回滚），`wired` 只可能是 `0` 或 `total_sgs`；
`partial_wired` 为保留能力、当前不可达，回滚前的成功接线数由 `wired_before_rollback` 上报。
`convert_all(..., on_progress=...)` 会在批量过程中逐材质向 UI 汇报进度，
界面在批次运行期间实时刷新进度条，而不是等全部完成后一次性拨动。

---
