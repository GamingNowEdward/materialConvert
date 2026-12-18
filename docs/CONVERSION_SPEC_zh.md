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

> `*` VRayMtl 的 `reflectionGlossiness` / `coatGlossiness` / `sheenGlossiness` 存的是 **glossiness**（与 roughness 互为 `1 - x`）。当源材质 `useRoughness=0`（glossiness 模式）时，转换前按 `1 - x` 反转；`useRoughness=1` 时该属性即 roughness，不反转。声明见 `config/material/VRayMtl.json` 的 `material.invert`（见 1.5 节）。`roughness`（`roughnessAmount`）是真实 roughness，不反转。

### 1.2 属性传递循环中跳过的属性

以下通用属性**不**经过主属性传递循环，由专门模块处理：

| 属性 | 处理模块 | 原因 |
|---|---|---|
| `normal_bump` | `_convert_bump_normal()` | 需要创建 bump/normal 节点或映射材质内联属性 |
| `displacementScale` | `_convert_displacement()` | 需要创建置换节点 |
| `displacementTexture` | `_convert_displacement()` | 需要创建置换节点 |

> 注意：颜色校正（CC）不是材质通用属性，因此不在本表中。CC 是挂在上游连接中的节点链，由 CC 转换逻辑单独查找并原地替换，见第三章。

### 1.3 值传递规则

- **V-Ray 自发光**按 `illumColor = emissionColor × emissionWeight` 转换。固定权重为 0 时，即使原颜色有贴图也输出黑色。权重为 1 时保留颜色输入。其他常量直接相乘。权重由接线驱动或贴图需要缩放时，在目标侧使用 `multiplyDivide`。转回时保留实际发光效果，仅凭合成后的颜色无法还原原始颜色、独立权重或已关闭的贴图。
- **V-Ray SSS** 可转换颜色和权重。`VRayMtl` 未映射 `subsurfaceRadius` 和 `subsurfaceScale`，从 V-Ray 转出时这两项使用目标默认值。即使 SSS 关闭，转换日志也会提示这一限制。SSS 权重非零、权重有接线或未映射的半径或缩放参数有接线时，会在转换结果中记为 issue 并警告。转换器不会另外创建 FastSSS 材质。
- **纹理连接**：通过 `_smart_connect()` 迁移，先尝试直连，失败则依次回退到 `outColor`、`outAlpha`，解决类型不兼容
- **Alpha Is Luminance** 仅在材质转换成功后执行。有 SG 时，须先完成全部 SG 接线。是否执行由目标渲染器在 `config/renderers.json` 的 `alpha_is_luminance` 策略控制（缺省 `true`；为 `false` 时在扫描前记 DEBUG 并跳过，不计入 issues；当前配置中 Redshift 为 `false`）。执行时按目标配置的**实际属性名**扫描目标材质所有连接，并**递归追踪上游**（穿越 CC/ramp/layeredTexture/bump 等中间节点），若发现链条中使用 `outAlpha` 输出，自动开启源纹理节点的 `alphaIsLuminance`（opacity 透明度通道豁免，避免误开真实 alpha 贴图）。
  - 自动开启成功时，每个节点记一条 `INFO`。已开启时记 `DEBUG`。这两种情况都不计入 `issues`。开启失败时记 `WARN` 并计入 `issues`，材质转换仍算成功。
  - 修改共享 `file` 节点可能影响其他使用其 `outAlpha` 的材质。
  - Maya 2024 实测，属性关闭时，若属性被锁定或由输入连接驱动，开启会失败。工具不会解锁或断开连接。属性已开启时无需写入。仅锁定节点时，仍能开启未锁定的属性。
- **数值**：直接复制（float/int）；**非有限值**（NaN / Inf）拒写并记入 `issues`（Maya 会静默接受 NaN，导致黑斑/渲染伪影）；若目标属性为 `float3`/`double3`（如 Arnold `opacity`/`subsurfaceRadius`、V-Ray `opacityMap`、Redshift `ms_radius`），自动广播为 (v, v, v)
- **颜色值**：直接复制（tuple/list，长度 >= 3）；若目标属性为 float，自动回退取第一个通道值
- **源属性反转**：若源配置在 `material.invert` 声明某通用属性，则按 `1 - x` 反转——数值直接反转，贴图/CC 连接在连向目标插槽的边上串入 Maya `reverse` 节点（不改动源链）
- **失败分流**：关键通道与非关键通道失败的处理、回滚与结果语义见第五章
- **各向异性符号不可映射**：`specularAnisotropy` 在 Arnold / RedshiftOpenPBR 上为无符号 `[0, 1]`，而 V-Ray / RedshiftMaterial 为 `[-1, 1]`（负值表示沿 x/u 轴拉伸）。源为负值、目标无符号时**无法一一映射**：按非关键失败处理（记入 `issues`，`converted` 仍 True），方向信息丢失；`rotation` 目前也不参与转换
- **连接链**：跨渲染器转换会原地替换任意深度的上游 CC 节点链；接线重定向、共享消费者影响与保存场景警告见 3.1 与 3.9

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

新 bump/normal 节点命名：`{源节点名}_{渲染器缩写}{Bump|Nrm}`（渲染器缩写来自 `config/renderers.json` 对应条目的 `short_name`，缺失时回退 renderer ID；`material.short_name` 是转换后材质命名后缀，不参与节点命名）。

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

### 3.1 先理解 CC 转换

颜色校正（Color Correction，下文简称 **CC**）通常不是材质自身的属性，而是接在材质输入上游的工具节点链。例如：

```text
file → RedshiftColorCorrection → 材质 baseColor
```

不同渲染器有各自的 CC 节点、参数单位和算法。转换器要做的是：

1. 在源材质上游找到 CC 节点，包括直连、经过中间节点或串联 CC 的链路。
2. 判断源 CC 的模式，读取参数并换算成通用参数。
3. 在目标渲染器创建原生 CC 节点，写入能表达的参数并回读。
4. 把原链接线重定向到新 CC，断开旧连接并保留旧节点。

转换流程：

```text
查找源 CC → 判断源模式 → 读取并换算参数 → 选择目标模式
→ 创建目标 CC、写模式/参数并回读 → 校验输入 → 原地替换接线
```

这不是简单复制参数值：两端的参数含义、单位和算法可能不同，所以只写入实测确认可表达的参数；不能表达的保留可表示部分并记 WARN。**源模式无法识别、读取失败、受驱动或不支持**时记为 WARN `issues`，不猜测参数，继续按 `target_modes` 选择目标模式并完成目标 CC 接线；**目标模式配置/选择、目标模式开关写入或验证、节点创建、CC 输入处理、关键接线失败，以及派生参数组合恢复无法确认（`recovery_failed`）**时为 critical，该材质转换失败并按材质回滚已改写的 CC 边（见第五章）。

> **警告：转换前请先保存场景。** 跨渲染器原地替换会改写原网络，并影响共享该 CC 的未选中材质。

### 3.2 当前已配置的 CC 节点

| 渲染器 | 节点类型 | 输入 / 输出 | 识别模式（源） | 作为目标时使用的模式 |
|---|---|---|---|---|
| Maya | `colorCorrect` | `inColor` / `outColor` | `default` | `default`（全部参数仅检测） |
| Arnold | `aiColorCorrect` | `input` / `outColor` | `default` | `default` |
| Redshift | `RedshiftColorCorrection` | `input` / `outColor` | `default`、`updated` | 只创建 `default` |
| V-Ray | `VRayColorCorrection` | `texture_map` / `outColor` | `standard`、`advanced_gain`、`advanced_fstops` | `advanced_gain`、`standard` |

上表是仓库当前自带的配置，不是固定白名单。支持的 CC 节点类型来自 `config/colorCorrection/` 目录：新增 CC 节点只需添加 `<node_type>.json`，定义模式、参数映射和默认目标即可，无需修改 Python 代码。新增**渲染器**需先在 `config/renderers.json` 注册并添加材质及可选 CC 配置；在现有 CC 映射能力内同样无需修改 Python（新增 CC 编码或算法仍需扩展 Python 与测试，见[CC 节点配置](CONFIG_GUIDE_zh.md#cc-node-config)的范围说明）。完整字段与步骤见[CC 节点配置](CONFIG_GUIDE_zh.md#cc-node-config)。

源模式识别与目标模式选择是两件事：源模式由节点 `when` 条件精确匹配唯一模式；目标模式另由 `target_modes` 按 3.8 的能力与顺序规则选择，未列入 `target_modes` 的模式仍可作为源模式识别（如 V-Ray `advanced_fstops`）。模式开关决定同一个节点使用哪套参数语义；不会猜测默认模式。

- **Redshift**：`xsiMode=false` 时，`updatedMode=false` 为 `default`，`updatedMode=true` 为 `updated`。Maya 中 `updatedMode` 的界面标签是 **Use HSV Conversion**。`xsiMode=true` 当前不匹配已支持模式。
- **V-Ray**：`lightness_mode=0` 为 `standard`；`lightness_mode=1` 时按 `adv_exposure_mode` 区分 `advanced_gain`（0）、`advanced_fstops`（1）和 `advanced_printer`（2，不支持）。
- **Maya / Arnold**：只有单一 `default` 模式，无模式开关条件。
- 模式开关缺失、被驱动、读取失败、无法唯一匹配或匹配到带 `unsupported_reason` 的模式时，报告“模式未知”或不支持：记 WARN `issues`（`switch_missing` / `switch_driven` / `switch_read_failed` / `no_mode_match` / `ambiguous_mode` / `unsupported_mode`），不猜测源参数，不阻止目标 CC 创建与接线。目标模式配置/选择或目标模式开关写入/回读/验证失败才是 critical（见 3.11）。

### 3.3 各渲染器的可写范围

下表说明目标 CC 会写哪些参数；“仅检测/报告”表示源值非中性时不会写入目标，只会记录 WARN。

| 渲染器 / 模式 | 写入目标的参数 | 仅检测/报告 |
|---|---|---|
| **Maya** `default` | 无（全部 `writable: false`） | `gain`、`offset`、`saturation`、`hue` |
| **Arnold** `default` | `gain`、`offset`、`gamma`、`contrast`、`contrast_pivot`、`saturation`、`hue` | 超出 `accepts` 范围/组合的值或算法不匹配 |
| **Redshift** `default` | `gain`（`level`；当前配置未声明 `range`/`accepts`） | `gamma`、`contrast`、`saturation`、`hue` |
| **Redshift** `updated` | `gain`（`level`，`accepts.range: [0, null]`）；实测范围内的 `saturation`、`gamma` | `contrast`、`hue`；范围外/未验证组合 |
| **V-Ray** `standard` | `offset`、`contrast`、`saturation`、`hue`（仅被选为目标模式且 `range`/`accepts` 与算法族兼容时写入） | `gain`（该模式未映射，报告 `not_mapped`）；超出范围或算法族不匹配的值 |
| **V-Ray** `advanced_gain` | `gain`、`offset`、受保护的 `gamma` 组合（通过派生属性写 `adv_contrast` / `adv_base` / `adv_brightness`） | `contrast`、`saturation`、`hue` |
| **V-Ray** `advanced_fstops` | 仅源侧解码，不作为目标模式 | — |
| **V-Ray** `advanced_printer` | 不支持 | — |

说明：

- Redshift 作为目标只创建 `default` 模式，因此降饱和度和 Gamma 规则只适用于从 Redshift `updated` 转出，不会写回 Redshift。
- V-Ray `advanced_gain` 的 Gamma 占用 `adv_contrast`，所以不能再同时表达另一项对比度操作；`advanced_fstops` 只用于读取源参数。
- `V-Ray standard` 在配置中允许写 `saturation`（`midpoint_scale`）与 `hue`（`hsv_rotation`），但**最终能否写入**取决于目标模式被选中、`range`/`accepts` 通过以及源/目标算法族一致：当前其他内置源的 saturation 使用 `hsv_scale` 或 `unknown`，与 `midpoint_scale` 不匹配，因此跨渲染器 saturation 仍记 WARN（`algorithm_mismatch` / `unsupported_algorithm`）；源/目标均为 `hsv_rotation` 且源值可写时（如 Arnold source → V-Ray `standard`），`hue` 会写入。`advanced_gain` 与源侧解码的 `advanced_fstops` 的 `saturation`、`hue` 为 `writable: false`，仅检测/报告；`advanced_gain` 的普通 `contrast` 映射使用 `power` 近似算法，也不写入。
- 目标模式按 `target_modes` 的顺序选择（见 3.8）；某个模式可作为源模式识别，但不在 `target_modes` 中（如 `advanced_fstops`），或不在本次能力选择中被选中，二者不要混同。
- 未验证、仅检测的映射在配置中标记 `writable: false`（`algorithm: "unknown"` 或 `"power"` 同样不可写）：源侧非中性值不会进入通用参数，目标侧永远不会写入该映射。

### 3.4 通用参数与中性值

转换器先把源 CC 的原始属性换算为以下通用参数，再按目标渲染器的能力编码写入：

| 通用参数 | 含义 | 中性值（不改变颜色） | 合并方式 |
|---|---|---|---|
| `gain` | RGB 亮度倍率 | `(1, 1, 1)` | 多项相乘 |
| `offset` | RGB 加法偏移 | `(0, 0, 0)` | 多项相加 |
| `gamma` | 明暗曲线 / Gamma | `1` | 单值 |
| `contrast` | 对比度 | `1` | 单值 |
| `contrast_pivot` | 调整对比度时保持不动的灰度 | 无统一默认值 | 单值 |
| `saturation` | 饱和度倍率 | `1` | 单值 |
| `hue` | 色相偏移，单位为度 | `0°` | 单值 |

不同渲染器的面板数值和单位可能不同：例如 Redshift 对比度中性值是 `0.5`，V-Ray 饱和度使用 +1 偏移编码。读取时换算成通用值，写入时再按目标编码换算回去。中性参数不写入目标，只记 DEBUG。

### 3.5 典型转换示例

以下示例的源都是 Redshift `updated` 模式下的 `RedshiftColorCorrection`。

**例子 1：只有 Level（`gain`）非中性**

```text
Level = 2.0
```

- Arnold：写 `multiply = 2`（其他增益路径写中性值，即 `exposure = 0`）。
- V-Ray Advanced Gain：写 `adv_brightness = 2`。

**例子 2：Level + Saturation**

```text
Level = 2.0，Saturation = 0.7
```

- Arnold：写 `multiply = 2`、`saturation = 0.7`。
- V-Ray Advanced Gain：只写 `adv_brightness = 2`，对 Saturation 记录 WARN（V-Ray 饱和度映射未确认，保留接线和其他可表示参数）。

**例子 3：Gamma + Level**

```text
Gamma = 1.5，Level = 1.25
```

- Arnold：写 `gamma = 1.5`、`multiply = 1.25`、`exposure = 0`。
- V-Ray Advanced Gain：写派生组合
  - `adv_contrast = 1.5`
  - `adv_base = 1`
  - `adv_brightness = 1.25 ** 1.5`

**例子 4：源 Contrast 失败导致 Arnold Gamma 被阻止**

Redshift `updated` 源参数：`Level = 1.25`、`Gamma = 1.5`、`Saturation = 1.0`、`Hue = 0.0`。Arnold 当前 `gamma` 映射的 `accepts.requires` 包含 `contrast: [1.0]`。

| 源 Contrast 状态 | 转换后的 Arnold Gamma 行为 |
|---|---|
| 原始值 `0.5`（解码为中性通用值 `1.0`） | 写入 Gamma `1.5`。 |
| 原始值 `0.2`（非中性，当前为 `writable: false`） | 不写入 Gamma。 |
| 读取失败 | 不写入 Gamma。 |
| 属性受驱动 | 不写入 Gamma。 |
| 已声明属性缺失 | 不写入 Gamma。 |

明确失败的 Contrast 无法证明满足所需的通用值 `1.0`，因此目标规划阶段对 Gamma 报告 `unsupported_combination`，不会回退为中性值。有效的 Gain `1.25` 仍保留（`multiply = 1.25`、`exposure = 0`）。源参数失败与目标依赖失败可以分别产生 issue，材质转换及有效接线继续。该依赖来自 Arnold 当前 Gamma 配置，其他目标渲染器按各自的 `accepts.requires` 规则判断。本示例说明参数映射与接线行为，不代表本次新增了渲染验证。

### 3.6 参数规则与限制

**基本规则**

- 源 CC 的模式必须精确匹配唯一模式；模式不明确时不猜测。源开关缺失、受驱动、读取失败、无匹配、歧义或不支持模式记 WARN `issues`，不推导源参数，但仍继续目标模式选择与接线。
- 参数缺失、被驱动、读取失败、形状非法、非有限值、越界、无法表达或算法族不匹配时，逐项记录 WARN `issues`。
- 能表达的参数尽量保留；不能表达的非中性参数只报告，不静默丢弃。
- `accepts` 限定实测支持的值域和跨参数组合（`contrast` / `contrast_pivot` 同样适用），基于解码后的通用值执行；源侧与目标侧守卫失败均记非 critical 的 WARN `issues`（`out_of_scope` / `unsupported_combination`），并保留其他可表示参数及接线。映射的 `range` 约束原生属性原始值，`accepts.range` 守卫解码后的通用值，Maya 属性硬范围则是独立的校验/写入限制。`contrast` 为中性值时保持中性处理，不校验或写入 pivot；非中性时动态 pivot 守卫失败会阻止 `contrast` 写入，不留下关联的孤立写入，`contrast` 守卫失败会同时移除关联 pivot。`fixed_pivot` 使用声明的常量 pivot，不要求也不校验动态 pivot 映射。
- 源侧 `writable: false`（以及 `algorithm: "unknown"` / `"power"` 等不可写映射）的非中性值只报告，不进入通用参数；目标侧从不写入。
- 未在配置中声明的属性不会自动上报。
- 同一源 CC 驱动多个材质通道时只创建一个目标 CC 并在所有通道间共享；同一批次内多个材质共享的源 CC 只转换一次并复用。
- 不插入 CC 补偿/辅助节点；同一目标节点上的 `derived` 输出与主映射一起编码，增益只保留一条路径。带 `derived` 的映射本身以及 `target_only` 映射不在源侧读取。
- 目标模式配置缺失/无可用目标模式、目标模式开关写入/回读/验证失败、建节点、CC 输入处理或关键接线失败，以及派生参数组合恢复无法确认的 `recovery_failed`，按 3.11 为 critical 并阻止 SG 提交；普通目标参数写入/回读/范围检查失败仅记 WARN `issues`。

<a id="cc-parameter-availability"></a>

**`accepts.requires` 的参数可用性**

源侧解码产生可用的通用参数及不可用参数集合；源侧已经明确失败的参数不会在目标侧重新被视为中性值。依赖检查按以下状态处理：

| 参数状态 | `requires` 依赖判断 |
|---|---|
| 明确为中性值 | 使用通用中性值。 |
| 源模式未声明该参数，且存在契约中性值 | 允许使用中性值回退。 |
| 无中性值且参数缺失 | 依赖不满足。 |
| 已声明属性缺失 | 不可用。 |
| 属性读取失败 | 不可用。 |
| 属性受驱动 | 不可用。 |
| 非中性且 `writable: false` | 不可用。 |
| 被 `accepts` 守卫拒绝 | 不可用。 |
| 其他明确解码或映射失败 | 不可用。 |

不可用状态会从源侧解码传递到目标参数规划阶段。目标 `accepts.requires` 引用明确失败的源参数时，该依赖不满足并记为非 critical WARN issue `unsupported_combination`；源参数自身失败与目标依赖失败可以分别产生 issue。每个候选目标模式都从同一源状态独立评估，失败状态不会在模式间互相污染。目标参数因自身检查失败或所需的源参数不可用而被排除后，不计入该模式的实际可表示参数数量，并会影响模式选择；其他可表示参数、目标 CC 创建及有效接线仍然保留。

同一个通用 `gain` 或 `offset` 对应多个原生源属性且仅部分贡献失败时，其他有效贡献仍会合并，有效合并结果仍可写入；但该参数同时标记为不可用，目标 `accepts.requires` 引用它时报告 `unsupported_combination`。部分失败既不能丢弃仍然可用的合并贡献，也不能让不完整的合并结果作为可靠依赖被错误放行。

**实测范围限制**

以下限制来自对 Redshift 2027.1.0 `updated` 模式的实测，不是 Redshift 属性本身的范围限制：

- Saturation 转 Arnold 只支持 `S ∈ [0, 1]`（降饱和度）。`S > 1` 和 `S < 0` 不支持。
- Gamma 只支持 `Gamma ∈ {1.5, 2}` 且 `Level ∈ {1, 1.25, 2}`，并包含中性 Level 1。
- Arnold 的 Gamma 映射要求其他非中性参数不参与（如 Gamma 与 Saturation 同时非中性时不写 Gamma，保留可表示的 Saturation / Level 部分）；V-Ray Advanced Gain 的 Gamma 组合要求 `offset` 为中性值。
- 对比度不写入目标：Redshift 对比度是非线性的，固定斜率的线性对比度无法同时匹配黑白端点和中间调；当前不插入辅助节点，只记录 WARN，并保留其他可表示参数。
- V-Ray `advanced_gain` 的 Gamma 通过 `adv_contrast` 表达，不能再同时表达另一项对比度操作；`advanced_gain`/`advanced_fstops` 的 `saturation` 与 `hue` 仅检测/报告（`writable: false`）；`standard` 模式的 `saturation`、`hue` 配置为可写，但最终写入受算法族匹配及 `range`/`accepts` 约束（见 3.3）；`advanced_fstops` 只作为源侧解码；Printer Lights 模式不支持。
- 含负分量的输入不在映射保证范围内；转换不读取或扫描贴图图像，未知纹理像素按非负假设处理。配置层守卫因映射而异：`accepts` 是支持值域/组合守卫，`range` 声明原生属性可编码范围并由 Config Validation 核对不超出 Maya 实际硬范围；`gamma <= 0` 在解码时以 `gamma_non_positive` 报 WARN。Redshift `updated` 的 `gain` 声明 `accepts.range: [0, null]`，因此 `Level < 0` 报 `out_of_scope` WARN；`updated` 的 `S < 0` 同样由 `accepts` 范围拒绝，其他 `writable: false` 映射的非中性值至少以不可写 WARN 报告。Redshift `default` 的 `level` 映射未声明 `range`/`accepts`，工具层在读取/规划阶段不拦截负值；只有目标侧映射范围或 Maya 原生属性硬范围写入失败时才会记 WARN，不能笼统保证所有模式下 `Level < 0` 都先报 WARN。
- 三端色卡验收标准为线性 RGB 逐通道绝对误差 ≤ `0.05`（24 个 ACEScg ColorChecker 2014 色块，对 Redshift 2027.1.0 `updated` 模式）。完整误差表、合成板测试、历史实景复验与最新实景复验见第七章：[7.1 历史实景复验](#cc-live-verification)、[7.2 最新实景复验](#cc-live-verification-current)、[7.3 三端色卡测试](#cc-results)。

### 3.7 Hue 周期、中心与范围

通用 Hue 是**有符号角度**，通用周期固定 360°。原始属性的每圈单位数（`period`）、中性原始值（`center`）与硬范围（`range`，端点可为空）在各自的 Hue 映射中声明：

| 渲染器 | 属性 | `period`（每圈原始单位） | `center`（中性原始值） | 硬范围 |
|---|---|---|---|---|
| **Maya** | `colorCorrect.hueShift` | 360 | 0 | `[0, +∞)`（软上限 360 不当作硬边界） |
| **Arnold** | `aiColorCorrect.hueShift` | 1 | 0 | 无硬范围（软范围 `[-1, 1]` 不限制写入） |
| **Redshift** | `RedshiftColorCorrection.hue` | 360 | 0 | `[0, 360]` |
| **V-Ray** | `hue_shift` | 360 | 0 | `[-180, 180]` |

- 解码：`度 = (raw - center) × 360 / period`。
- 编码：`raw = center + 度 × period / 360`，再加减整数个目标周期，在目标硬范围内选择最接近中性（`center`）的代表值；无硬范围时保留换算值；范围内无代表值则报告不可表示且不写入。
- 以下只演示单位换算。当前 Redshift Hue 仅检测，不会写入目标：`hue=90` → Arnold `hueShift=0.25`、V-Ray `hue_shift=90`；`hue=270` → Arnold `hueShift=0.75`、V-Ray `hue_shift=-90`（取最接近中性 0 的代表值）。

### 3.8 目标模式选择与写入顺序

**目标模式选择**

目标模式按 `target_modes` 顺序选择：完整覆盖所有非中性参数的模式优先；否则选择可表示参数最多的模式，平手取靠前。算法族必须相同且非 `unknown`；线性对比度需 pivot 与目标 `fixed_pivot` 匹配或目标可写 `contrast_pivot`。当前不写入近似规则、不插入补偿节点、不重排组合顺序；带 `derived` 的映射本身和 `target_only` 映射在源侧跳过（源侧不读取/不推理，不把 V-Ray Advanced Contrast 等目标专用映射误读为源 Gamma）；同一原生目标 CC 上的 `derived` 输出（`constant` / `power`）在目标编码时与主映射一起编码，`gain` 仍只有一条路径。算法族、`range` 或 `accepts` 不满足的参数记 WARN `issues`，不写入该参数，但保留其他可表示参数及可用接线；失败参数不计入该模式的可表示集合，依赖参数的 `requires` 校验将其视为不可用，而不是原始值或中性值。每个候选目标模式都从同一源不可用集合独立评估，模式之间不会互相污染失败状态；最终的可表示参数数量决定目标模式选择。

**写入顺序**

1. 创建目标 CC 节点。
2. 按 `when` 顺序写入并回读验证目标模式开关；失败为 critical，阻止 SG 提交。
3. 按 `params` 顺序写入可表示的非中性参数及其 `derived` 输出。同一通用参数有多个映射时，先把其他路径写成原始中性值，再写选中编码；被其他映射 `derived` 占用的重复属性不重复写。
4. 回读并按 float32 容差核对与范围检查；普通写入/回读失败记 WARN `issues`，不放弃可用接线。
5. 暂存并校验目标 CC 输入（已连接输入或常量 RGB，见 3.9）。
6. 将源 CC 的全部下游信号插槽重定向到替换节点，并断开被替换的旧连接（含旧 CC 输入），保留中间节点与旧 CC。
7. 连接目标材质通道。

材质失败时回滚该材质已改写的 CC 边并上报回滚失败（见第五章）。

**问题去重与缓存**

- 问题按 `(源 CC 节点, 目标渲染器, 参数或开关, 原因码)` 在单个材质内去重。
- 消息包含节点、参数/开关、原始值、尝试值与原因；不从日志反解析结果。
- 每个材质开始时 `begin_material()` 清空材质级问题状态但保留批次复用缓存；`reset()` / `end_batch()` 清空复用与问题缓存。批次内共享源 CC 只转换一次，其替换节点在后续材质中复用；失败的目标 CC 不进入复用缓存。

### 3.9 接线查找与原地替换

**查找方式**

- 直连检测：材质属性直接连接到 CC 节点时立即识别。
- 上游搜索：通过 `listHistory()` 与上游连接遍历，扫描任意深度的上游历史，包括中间节点（`layeredTexture`、`ramp`、`multiplyDivide` 等）与串联 CC。

**原地替换**

跨渲染器转换会原地替换每个上游 CC 节点，不受链路深度或共享范围限制。

1. 为每个源 CC 创建目标 CC，并转移输入：
   - 源 CC 配置输入有上游连接 → 把该上游接到目标 CC 的配置输入。
   - 无上游连接 → 读取源常量输入 RGB（含黑色与 Maya 嵌套 getAttr 形状），写入目标 CC 输入并回读验证。
   - 输入连接查询只查入向，并区分查询失败与未连接；查询或读取/写入/验证失败为 critical。
2. 将源 CC 的全部下游信号插槽重定向到新 CC，包括：
   - 源材质；
   - 未选中但共享该 CC 的材质；
   - 中间节点和下游分支；
   - `outAlpha` / 分量等精确输出插槽。
3. 断开被替换的旧连接（含旧 CC 输入），保留旧 CC 节点和中间节点。

- 不复制中间节点或 CC，不插入 CC 补偿/辅助节点。
- 串联 CC 按原顺序逐级替换。
- 同渲染器转换直接复用既有 CC 链，不改写网络。
- 同一源 CC 跨通道或批次共享时只创建一个目标 CC 并复用；同一批次内多个材质共享的源 CC 只转换一次。

<a id="cc-missing-config"></a>

**CC 配置缺失时的降级行为**

| 情况 | 行为 |
|---|---|
| 整个 `config/colorCorrection/` 目录缺失，或 CC 配置校验失败（加载阶段） | `ConfigLoader` 记录 ERROR 并拒绝整套 CC 配置（不发布部分索引）；源 CC 不再被识别，属性传递按普通连接经 `_smart_connect` 把上游插槽（直连时为源 CC 输出，间接链时为中间节点输出）连到目标材质属性；源网络不改写，转换阶段不产生 CC 专用 issue（配置错误已在加载/校验报告）。同样，未出现在已加载配置中的上游 CC 节点类型按普通连接保留在原链中。 |
| 源 CC 已识别、配置已加载，但目标渲染器没有 CC 配置：直连 CC 且有上游输入连接 | 把源 CC 的原始上游输入插槽直接连到目标材质属性（绕过 CC）；连接失败为 critical，材质转换失败；源网络不改写。 |
| 同上：直连 CC 但仅有常量输入（无上游输入连接） | 没有可回退的原始输入插槽，记 critical（`no CC input to fall back to ...`），材质转换失败，目标材质通道不接线；不把常量复制到不存在的目标 CC。 |
| 同上：存在中间节点的间接链路（multi-hop） | 记非 critical 的 `unsupported` issue（`multi-hop CC chain through <node>`）；源网络保持不动，目标材质通道保持未接线；材质仍计为转换成功并进入 `with_issues`。 |

> **警告：转换前请先保存场景。** 跨渲染器原地替换会改写原网络，并影响共享该 CC 的未选中材质。整批转换位于单个 Maya Undo chunk 中；若某材质在改写 CC 边后失败，只回滚该材质的 CC 接线并上报回滚失败，之前成功的材质保持不变（见第五章）。

### 3.10 节点命名

新 CC 节点命名：`{源CC名}_{渲染器缩写}`（缩写规则同 2.5 节）

- `cc_test_color` → Redshift → `cc_test_color_rs`
- `CC_sofa_sss` → Arnold → `CC_sofa_sss_ai`

### 3.11 失败处理与回滚

| 情况 | 结果 |
|---|---|
| 受支持转换成功或参数为中性值 | 记 DEBUG，不计问题，不弹 WARN。 |
| 源模式无法识别/读取失败/受驱动/无匹配/歧义/不支持模式；源参数缺失、驱动、读取失败、形状非法、非有限、越界、未验证、`writable: false` 或不可写算法（`unsupported_algorithm` / `approximate_rule`）；目标映射不可表达、算法族不匹配或 `range`/`accepts` 不满足；普通目标参数写入、回读或范围核对失败 | 记 WARN 和 `issues`，保留其他可用参数及接线。源模式未知时不写入源参数，但仍继续按 `target_modes` 创建目标 CC 并接线；成功材质计入 `with_issues`。 |
| 目标模式配置缺失/无可用目标模式（`mode_configuration_failed`）、目标模式开关写入/回读/验证失败（`mode_switch_failed` / `mode_verify_failed`）、建节点失败（`node_create_failed`）、CC 输入查询/读取/写入/验证/连接失败（`input_*`）、关键接线失败（边快照/重定向/旧输入断开/输出连接失败） | 记 ERROR，材质转换失败，不提交新的 SG 接线；该材质已改写的 CC 边回滚，回滚失败记入 `rollback_failures` / `reason`。 |
| 同一原生 CC 上的派生参数组合写入/回读失败后恢复 | 单次参数写入/回读失败先记 WARN `issues` 并尝试恢复到安全状态；恢复成功记 INFO 并保留可用接线；恢复无法确认时记 critical `recovery_failed`，材质转换失败、回滚该材质 CC 边并阻止 SG 提交。 |

源模式未知与目标模式失败不要混同：前者是 WARN `issues`，不阻止目标 CC 创建与接线；后者为目标模式配置/开关/验证失败，是 critical。失败的目标 CC 节点不会进入复用缓存。完整的材质失败分流与 SG 事务见第五章。

V-Ray 的 Gamma、Base 和增益一起校验。若 Base 已锁定但未受驱动、回读值也正确，保留警告并继续；组合写入失败时尝试恢复普通亮度，无法确认恢复成功则按 `recovery_failed` 阻止提交。

### 3.12 配置入口

CC 配置的唯一来源是 `config/colorCorrection/`：

- `common.json` 声明通用参数（`type`/`neutral`/`combine`；通用 Hue 周期固定 360°，无 `period` 字段）；其余文件按 Maya `node_type` 命名（必须为 `<node_type>.json`，无版本字段、无旧单文件/双读兼容），每个渲染器有唯一 `default_target`。
- 字段集合、`modes`/`target_modes`、`when`、`params`、全部 `encoding`/`algorithm`、`fixed_pivot`、`range`、`period`/`center`、`writable`、`accepts`、`derived`、`target_only` 与 `unsupported_reason` 的语法和约束集中在[CC 节点配置](CONFIG_GUIDE_zh.md#cc-node-config)，本规格不重复维护。
- 每条映射的原生 Maya 属性类型与通用参数类型由 `encoding` 经 `core/config/cc_encoding.py` 共享表推导；未登记编码直接报错不兜底。参数映射与 `derived` 输出不写 `type`（出现即按未知字段拒绝）。加载器将推导后的原生 `mapping.type` 交给 `validator.py` 核对 Maya 实际属性类型/枚举/硬范围。
- 禁止在 Python 中硬编码 CC 渲染器名、节点类型、属性名或维护 CC 类型列表。

完整字段定义、示例与新增节点步骤见[CC 节点配置](CONFIG_GUIDE_zh.md#cc-node-config)。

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

新置换节点命名：`{源材质名}_{渲染器缩写}Disp`（缩写规则同 2.5 节）

- `M_sofa` → Redshift → `M_sofa_rsDisp`
- `M_sofa` → Arnold/V-Ray → `M_sofa_aiDisp` / `M_sofa_vrayDisp`

Arnold ↔ V-Ray 互转时不创建置换节点（跳过）。

### 4.6 多 ShadingEngine 置换

置换挂在 **shadingEngine** 上而不是材质上。当一个材质同时驱动多个 SG 时，转换现在**按 SG 逐一执行**：转换器枚举源材质驱动的全部 `shadingEngine` 并分别转换其置换。共享同一份源置换（相同纹理插头 + scale）的 SG 复用同一个目标置换节点；各自独立置换的 SG 分别获得转换后的节点。

---

## 五、事务、结果与失败语义

### 5.1 转换结果模型

- `material_convert/core/conversion/results.py`：每个材质产出一个 `ConversionResult`（`created` / `converted` / `wired` / `total_sgs` / `skipped` / `reason` / `sg_failures` / `restored` / `wired_before_rollback` / `rollback_failures`）+ `summarize_results()`。
- `material_convert/core/builder/results.py`：Builder 使用 `BuildResult`（`material` / `new_material` / `built` / `reason` / `issues` / `failures`）+ `summarize_build_results()`。
- 各转换器共用 `TransferOutcome`（`ok` / `issues` / `critical` / `unsupported`，`bool(outcome) == ok`），纯 Python 可单测，core 与 UI 共用。

状态语义：

- **`unwired`**：材质创建成功但全部 SG 接线失败（判定为 `total_sgs > 0 and wired == 0 and bool(sg_failures)`），计入失败——场景仍渲染旧材质，绝不静默报成功。`summarize_results` 优先判定它，否则批次日志的 `unwired` 计数恒为 0。
- 按“任一失败即回滚”，`wired` 只会是 `0` 或 `total_sgs`。`partial_wired` 是保留的模型能力、当前不可达；回滚前成功接线数由 `wired_before_rollback` 保留并上报。
- `total_sgs == 0` 的浮动材质不计入失败。
- SG 枚举失败（`_find_shading_engines` 查询抛异常）在创建目标材质之前中止转换、设置 `reason` 并计入失败。
- 已是目标类型或按规则跳过的材质计入 `skipped`，不计入失败。

### 5.2 失败分流

- **关键通道失败**（前置条件 / CC 链 / bump-normal / displacement）：整个材质转换失败，设置 `reason`，`converted=False`，中止转换；CC 的关键失败包括目标模式配置/选择失败、目标模式开关设置/回读/验证失败、节点创建失败、关键接线失败、CC 输入查询/读取/写入/验证/连接失败，以及派生参数组合恢复失败（`recovery_failed`）（见 3.11）。
- **非关键通道失败与显式不支持**（单个属性 / emission / alphaIsLuminance / reverse / 不支持的空间或拓扑 / CC 源模式未知或目标无配置的间接链 / CC 普通参数写入/回读失败）：记入 `ConversionResult.issues`，`converted` 仍为 True，汇总计入 `with_issues`，`convert_all` 输出 WARN。
- **所有失败都必须可见**：不得静默跳过或静默返回成功；单条属性/参数问题逐项写入 `issues`，日志消息带节点、参数/开关、原始值、尝试值与原因。

### 5.3 ShadingEngine 接线事务

1. 提交前先 `_snapshot_sg_wiring()` 记录每个 SG 的 `surfaceShader` 与 `displacementShader` 上游，返回 `(snapshot, unreadable)`。
2. 快照完整时依次提交 surface、置换；任一提交失败 → `_restore_sg_wiring(snapshot, touched)` **只回滚本次实际改写过的 SG**（未改写的 SG 不误恢复、不制造假警报）。`result.restored` / `sg_failures` / `wired_before_rollback` 记录恢复情况，`converted=False`；锁定插槽无法恢复时记 ERROR，绝不留下“一半新材质”的未报告场景。
3. 快照不完整（任一槽读取失败）时在改接前中止：
   - `reason` 设为 `failed to snapshot shading engine wiring`；
   - 不可读槽记入 `sg_failures`；
   - `wired=0`，`converted=False`（材质已创建但未接线，结果计入 `unwired`）；
   - 场景零改动，原 SG 接线和贴图亮度设置保持不变，新材质保留在场景中。

### 5.4 CC 边事务与批处理

- 每个材质独立开启 CC 边事务：该材质转换失败或 SG 提交失败时，恢复该材质重定向过的 CC 边和旧 CC 输入。
- 回滚失败记入 `ConversionResult.rollback_failures` 与 `reason`，并写 ERROR 日志。
- 同一批次中之前已成功的材质保留转换结果；整批转换包裹在单个 Maya Undo chunk 中，一次 Ctrl+Z 可撤销整批。
- 共享源 CC 的复用与缓存生命周期见 3.8；失败的目标 CC 不进入复用缓存。

### 5.5 批量转换流程

UI 支持同时批量转换多个材质：

1. 在 Hypershade 中选中材质或在视口中选中物体。
2. 工具自动识别每个材质的渲染器类型。
3. 已是目标类型的材质自动跳过。
4. 其余材质依次转换。
5. 转换完成后自动选中新创建的材质。

`convert_all(..., on_progress=...)` 在批量过程中逐材质向 UI 汇报进度，界面在批次运行期间实时刷新进度条，而不是等全部完成后一次性更新。

---

## 六、基础约定与兼容性

### 6.1 节点创建与 Hypershade 注册

所有节点类型均使用 `cmds.shadingNode()` 创建，确保自动注册到 Hypershade：

| 节点类型 | shadingNode 模式 |
|---|---|
| 材质 | `asShader=True` |
| 凹凸/法线 | `asUtility=True` |
| 颜色校正 | `asUtility=True` |
| 置换 | `asUtility=True` |

### 6.2 旧节点处理

转换后的**材质**、**凹凸/法线节点**、**颜色校正节点**、**置换节点**均**保留在场景中**并断开与 shadingEngine 的连接，**不会删除**，便于手动对比或回滚。

### 6.3 纹理连接兼容性

所有纹理连接均通过 `_smart_connect()` 处理，按顺序尝试三种连接方式：

1. **直连**：`cmds.connectAttr(src_plug, dst_plug, force=True)`
2. **outColor**：`src_node.outColor → dst_plug`（解决 float → color 类型不兼容）
3. **outAlpha**：`src_node.outAlpha → dst_plug`（解决 alpha → float 类型不兼容）

---

## 七、验证与误差边界

<a id="cc-live-verification"></a>

### 7.1 历史实景复验（启用新映射前）

2026-12-17，Maya 2024。两个目标分别从原始场景开始，10 个引用文件和原文件的哈希均未改变。仅测试 RedshiftMaterial，排除 8 个 RedshiftStandardMaterial。

| 检查项 | Arnold aiOpenPBRSurface | V-Ray VRayMtl |
|---|---:|---:|
| 材质和 SG 接线成功 | 203/203 | 203/203 |
| CC 有效倍率回读正确 | 49/49 | 49/49 |
| 转换失败 | 0 | 0 |
| 有提示的材质 | 46 | 41 |

共识别 53 个源 CC，49 个用于本轮转换。Arnold 原有 49 个倍率误映射、V-Ray 原有 37 个亮度越界问题均已解决。这里验证的是参数和连接，不能据此判断整张画面一致。本轮当时有 38 个材质涉及暂不转换的参数，其中 36 个是饱和度、1 个是对比度、1 个是 Gamma；这些新映射在该轮尚未完成实景复验；2026-12-19 的最新实景复验见 7.2。

另外，工具在内存中开启了部分源贴图的 Alpha Is Luminance，Arnold 涉及 9 个节点、8 个材质，V-Ray 涉及 3 个节点、3 个材质。共享这些贴图的其他连接也可能受影响。

两端的亮度参考测试各通过 4 组。合成参考场景为 64×64 全帧平面；Arnold 合成参考场景需断开默认 `defaultArnoldRenderOptions.imagers` 连接以关闭降噪等后处理，V-Ray 合成场景保持不变；运行要求新建空 `--out-dir`。实景预览中 Arnold 出现洋红轮廓，V-Ray 接近全黑，未通过外观验收。

<a id="cc-live-verification-current"></a>

### 7.2 最新实景复验（2026-12-19）

2026-12-19，基准提交 `343894c`。环境：Maya 2024、Python 3.10.8、MtoA 5.5.6.2、Redshift 2027.1.0、V-Ray 7.40.02、lookdevKit 1.0，OCIO 使用 `ACEScg`。仅转换 `RedshiftMaterial`，排除 8 个 `RedshiftStandardMaterial`；Arnold 与 V-Ray 分别在独立进程中从原始场景转换，不保存场景、不修改引用文件、未执行渲染。原场景及全部引用文件的哈希在转换前后保持一致。

| 检查项 | Arnold 历史 | Arnold 当前 | V-Ray 历史 | V-Ray 当前 |
|---|---:|---:|---:|---:|
| 转换成功 | 203/203 | 203/203 | 203/203 | 203/203 |
| CC 有效倍率验证 | 49/49 | 49/49 | 49/49 | 49/49 |
| 转换失败 | 0 | 0 | 0 | 0 |
| 有 issues 的材质 | 46 | 1 | 41 | 37 |

当前转换耗时（仅材质转换阶段）：Arnold 约 2.24 秒，V-Ray 约 2.27 秒；不包含 Maya 启动、场景加载及完整诊断耗时，不作为固定性能承诺。

- 两端均完成 203 个材质及其 SG 接线；共识别 53 个源 CC，其中 49 个参与转换，另外 4 个仅服务排除材质并保持不动。
- Arnold 原有倍率误映射问题未复现；V-Ray 原有 37 个 Brightness 越界问题未复现。
- Arnold 的 36 个 `Saturation=0.7` 均正确映射；`Gamma=1.5 / Level=1.25` 组合在 Arnold 与 V-Ray 均正确映射，V-Ray Gamma 派生参数组实际回读符合预期。
- 两端均保留 1 个非中性 Contrast 的 `not_writable` 提示；V-Ray 另有 36 个 Saturation 的 `unsupported_algorithm` 提示。V-Ray 当前 37 个问题由上述两类组成，与历史上的 37 个 Brightness 越界问题原因不同。剩余提示均属于当前正式配置定义的预期降级。

**CC 原地替换。** 转换保留旧 CC 节点；目标 CC 正确接管上游输入并重定向下游连接；`layeredTexture` 中间节点原位保留、不复制；每个目标实际参与转换的 `outColorR` 分量路径为 1 条，并正确转换，场景中另一条 `outColorR` 路径仅属于被排除材质且保持不变；未增加 CC 补偿节点或辅助节点。共享 CC、串联 CC 和常量输入通过独立合成的真实 Maya 场景验证。

**跨阶段失败状态传递。** 专项验证包含 6 个主用例和 8 个补充用例。Contrast 为中性值时允许 Gamma 正常写入；非中性且不可写的 Contrast、受真实上游节点驱动的 Contrast、读取失败、属性缺失，以及超范围 Saturation，均能正确阻止依赖它们的 Gamma 写入。验证记录了实际写入调用，不仅依据目标属性默认值判断；有效 Gain 及接线保留，源参数失败与目标依赖失败分别报告，且不影响同批次其他材质或候选目标模式。`read_failed` 与 `missing_attribute` 为局部故障注入，其余主用例使用真实 Maya 节点与属性。

本次验证覆盖参数映射、实际属性回读、节点网络、SG 接线和问题上报；未执行实际渲染，不代表最终画面或像素一致。客户场景没有置换连接，不能据此宣称完成实景置换转换验证。历史色卡误差验收标准仍为线性 RGB 逐通道绝对误差 ≤ 0.05；本次结果不重新解释或覆盖 7.3 的历史色卡实验结果。

<a id="cc-results"></a>

### 7.3 三端色卡测试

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

修改映射后运行[自动化测试](../tests/README.md)，如有本地归档，再用参考渲染脚本 `opencode/cc_lab/p7_reference_render.py` 复核亮度。配置字段与新增节点步骤见[CC 节点配置](CONFIG_GUIDE_zh.md#cc-node-config)。
