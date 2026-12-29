# 兼容性与已知限制

[English](COMPATIBILITY.md) | **简体中文** · [首页](../README_zh.md)

本指南说明 materialConvert 当前配置支持的全部渲染器、材质、节点链和纹理功能的兼容性与已知限制，对应版本标识 `v1.1.1`。内容依据仓库内 `config/` 中的实际配置、转换与构建代码，以及当前已有的验证记录；验证记录只证明其明确列出的条件、资产和组合，不代表所有未被测组合的外观或像素等价。本指南没有新增或重新执行渲染。

## 一、范围与图例

### 1.1 标记含义

| 标记 | 含义 |
|---|---|
| **支持** | 配置存在对应映射或有明确流程，按该节列出的条件直接传递或构建。 |
| **条件支持** | 只在列出的模式、前置条件、范围、值域或依赖组合满足时读写；不满足时报告原因，是否阻止提交见对应小节。 |
| **近似** | 使用公式、统计量或换算表达；不等同于原参数的精确重建，记 WARN `issues`，必须复核渲染。 |
| **仅检测/报告** | 映射为 `writable: false` 或算法为 `unknown`；源侧非中性值只报告、不进入通用参数，目标侧从不写入。 |
| **未映射/省略** | 目标端没有该通用属性的映射。源值非中性、非黑或有连接时按该节规则记 WARN `issues`，不阻止材质提交。 |
| **关键失败/拒绝** | 记 ERROR；材质 `converted=False`，按事务回滚该材质已改写的 CC 边，不提交新的 SG 接线。 |
| **未验证** | 缺少渲染或端到端验证证据；即使配置或单元测试允许，也不承诺外观、任意组合或未测输入的结果。 |

`issue`（警告）与 `critical`（关键失败）不同：除本指南特别标明为关键失败的情况外，参数读取失败、不可写、算法不匹配、缺少目标映射、金属度近似及被拒绝的反向推断、外来节点模式警告等只记入 `issues`。材质 `converted` 仍为 `True`，计入 `with_issues`。关键失败发生在属性前置条件、CC 链、bump/normal、置换或 SG 提交等阶段，阻止该材质提交并触发对应回滚。

## 二、支持版本与环境

### 2.1 运行环境

- **工具版本：** `VERSION` 为 `v1.1.1`；主窗口标题显示 `Material Builder & Converter v1.1.1`。
- **Maya：** Windows 上的 Maya 2024 及更高版本，使用 Maya 自带 PySide。工具运行时零外部依赖，只使用 `maya.cmds`。
- **RenderMan：** `PxrSurface` 的转换与构建仅面向 **Maya 2027 上的 RenderMan for Maya 28.0**（插件 `RenderMan_for_Maya`）；`PxrColorCorrect`、`PxrBump`、`PxrNormalMap`、`PxrDisplace` 使用同一环境。其他 RenderMan 材质（例如 Radiance 或 PxrLayer 材质）未配置，其他 RenderMan 版本未验证。
- **渲染器插件：** 转换或构建到某渲染器时需要该渲染器插件已安装且可加载。转换需要使用目标材质/节点类型；配置校验对未安装插件整组标为 SKIP，不误报拼写错误。
- **验证环境：** CC 实景与三端实验环境为 Maya 2024、Python 3.10.8、MtoA 5.5.6.2、Redshift 2027.1.0、V-Ray 7.40.02、lookdevKit 1.0，OCIO 使用 `ACEScg`；KitBash3D Storefronts 报告使用 Maya 2024、MtoA 5.5.6.2、Redshift 2026、V-Ray 7。RenderMan 实验与正式转换器验收使用 Maya 2027、RenderMan for Maya 28.0。离线测试套件在 Ubuntu、Python 3.11 与 PySide6 上运行，Maya 集成套件本地通过 `mayapy` 运行，不进 CI；这是开发/CI 环境，不是用户运行环境要求。
- **配置校验：** Log 标签页的 Config Validation 在 Maya 中创建临时节点核对 `node_type`、属性拼写、类型、枚举、范围及注册表跨引用；有错误的配置目录被整体拒绝（CC 目录尤其为原子拒绝），不会发布半成品。JSON 配置中的 `plugin` 仅归属对应材质或 CC 节点。

### 2.2 渲染器注册表

| 渲染器 | 注册 ID | 节点缩写 | 插件 | SG 表面/置换插槽 | `alpha_is_luminance` | 默认 CC 节点 | 已配置材质类型 |
|---|---|---|---|---|---|---|---|
| Arnold | `arnold` | `ai` | `mtoa` | `surfaceShader` / `displacementShader`（默认） | `true`（默认） | `aiColorCorrect` | `aiOpenPBRSurface`、`aiStandardSurface` |
| Maya | `maya` | 未声明，回退 `maya` | —（原生；`colorCorrect` 使用 `lookdevKit`） | 默认 | `true`（默认；无材质目标） | `colorCorrect` | —（`native` 分组，不能作为 `material.renderer`） |
| Redshift | `redshift` | `rs` | `redshift4maya` | 默认 | `false` | `RedshiftColorCorrection` | `RedshiftMaterial`、`RedshiftOpenPBRMaterial`、`RedshiftStandardMaterial` |
| RenderMan | `renderman` | `rm` | `RenderMan_for_Maya` | `rman__surface` / `rman__displacement` | `false` | `PxrColorCorrect` | `PxrSurface` |
| V-Ray | `vray` | `vray` | `vrayformaya` | 默认 | `true`（默认） | `VRayColorCorrection` | `VRayMtl` |

补充约定：

- **专用 SG 插槽：** 渲染器在 `config/renderers.json` 中声明 `surface_slot` / `displacement_slot`；当前只有 RenderMan 声明专用插槽。转换器和 Material Builder 在 SG 上存在专用属性时优先使用，否则回退标准 Maya 插槽（Builder 记 WARN，转换器记 DEBUG）。
- **RenderMan 外来节点模式：** `native_patterns` 列出 `PxrTexture`、`PxrRemap`、`PxrDispTransform`、`PxrMetallicWorkflow`、`PxrMix`、`PxrArithmetic`、`PxrLayer`、`PxrLayerMixer`。跨渲染器导出 RenderMan 材质到其他目标时，上游历史中出现这些类型会记 WARN issue（置换会跳过并报告）；转换器不求值、不改写它们。历史查询失败记 `Unverified upstream pattern`。
- **Alpha Is Luminance 策略：** 缺省为 `true`，Redshift 与 RenderMan 显式为 `false`；详见 4.6。
- **渲染器级限制：** `config/renderers.json` 缺失或损坏时整组拒绝依赖它的材质、CC 与 bumpNormal 配置，不回退内置名单；未注册渲染器的材质、CC 或 bumpNormal 段不发布。`native` 分组没有材质配置，只提供原生 `colorCorrect` CC、`bump2d` 凹凸/法线和默认光色约定。

### 2.3 材质类型

| 材质类型 | UI 名称 | 渲染器 | 插件 | 转换后缀 | Builder 支持 | 备注 |
|---|---|---|---|---|---|---|
| `aiOpenPBRSurface` | Arnold OpenPBR Surface | Arnold | `mtoa` | `_aiPBR` | 是 | 27 个通用属性均有直接映射 |
| `aiStandardSurface` | Arnold Standard Surface | Arnold | `mtoa` | `_aiStd` | 是 | 27 个通用属性均有直接映射 |
| `PxrSurface` | RenderMan PxrSurface | RenderMan | `RenderMan_for_Maya` | `_pxrSurf` | 是 | 仅 Maya 2027 / RfM 28.0；无直接 metallic，无 `specularWeight` / `specularColor` / `coatWeight` / `coatColor` / `coatIor` / `subsurfaceRadius` / `subsurfaceScale` / `fuzzRoughness` |
| `RedshiftMaterial` | Redshift Material | Redshift | `redshift4maya` | `_rsStd` | 是 | 材质级与 metallic 前置条件见 4.5 |
| `RedshiftOpenPBRMaterial` | Redshift OpenPBR | Redshift | `redshift4maya` | `_rsPBR` | 是 | 27 个通用属性均有直接映射 |
| `RedshiftStandardMaterial` | Redshift Standard Material | Redshift | `redshift4maya` | `_rsStdMat` | 是 | 27 个通用属性均有直接映射 |
| `VRayMtl` | V-Ray | V-Ray | `vrayformaya` | `_vray` | 是 | 自发光颜色权重折叠；缺 `subsurfaceRadius` / `subsurfaceScale` / `emissionWeight` |

所有已配置材质输出属性均为 `outColor`（PxrSurface 在配置中显式声明，其余采用默认）。新增或未知材质类型不在本指南覆盖范围内；新增配置后可自动出现在目标列表，但 Builder 只支持已实现的通道策略。

## 三、转换方向与双向支持

当前 7 种材质类型在配置上可作为源和目标参与任意跨类型转换，共 42 个有向方向（7 × 6）；同类型材质自动跳过，不创建新材质。下表行是源、列是目标；`可转` 表示配置支持并可生成该类型目标材质，`跳过` 表示同类型跳过。

| 源 \ 目标 | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `aiOpenPBRSurface` | 跳过 | 可转 | 可转 | 可转 | 可转 | 可转 | 可转 |
| `aiStandardSurface` | 可转 | 跳过 | 可转 | 可转 | 可转 | 可转 | 可转 |
| `PxrSurface` | 可转 | 可转 | 跳过 | 可转 | 可转 | 可转 | 可转 |
| `RedshiftMaterial` | 可转 | 可转 | 可转 | 跳过 | 可转 | 可转 | 可转 |
| `RedshiftOpenPBRMaterial` | 可转 | 可转 | 可转 | 可转 | 跳过 | 可转 | 可转 |
| `RedshiftStandardMaterial` | 可转 | 可转 | 可转 | 可转 | 可转 | 跳过 | 可转 |
| `VRayMtl` | 可转 | 可转 | 可转 | 可转 | 可转 | 可转 | 跳过 |

双向支持的条件与边界：

- **不是全属性等价：** 上表只说明方向和材质创建可用。每个通道的具体映射、近似、未映射省略和关键拒绝见第四至第九章；某通道没有目标映射会产生 WARN `issues`，不代表整材质转换失败。
- **前置条件：** 目标插件必须能创建节点；材质/通道前置条件失败（例如 V-Ray `useRoughness=1` 无法写入）为关键失败并中止该材质。CC 链的关键失败、目标插槽已有无关连接、SG 快照不完整等同样阻止提交，见第十一章。
- **RenderMan 验证边界：** 配置上 `PxrSurface` 与其余 6 种材质双向可转，但当前正式转换器验收与实渲只覆盖 Arnold 两种材质 ↔ `PxrSurface`；其余方向仅由配置/单测覆盖，未做整批实景或渲染验收，详见第十二章。
- **同渲染器转换：** 同类型材质跳过；若同渲染器上下游存在 CC 链，直接复用既有链而不改写网络。跨渲染器才原地替换 CC。
- **旧节点保留：** 转换只创建目标材质及必要的新节点，不删除源材质、旧 bump/normal、旧 CC、中间节点或旧置换节点；仅断开被转换链接并完成 SG 重接。

## 四、材质属性映射与值规则

每张表列出每种材质的通用属性到 Maya 原生属性的直接映射；`—` 表示该材质没有此通用属性映射。所有值传递都遵循 4.5 的通用规则及第五章的金属度路径。

### 4.1 基础与高光通道

| 通用属性 | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `baseColor` | `baseColor` | `baseColor` | `diffuseColor` | `diffuse_color` | `base_color` | `base_color` | `color` |
| `baseColorWeight` | `baseWeight` | `base` | `diffuseGain` | `diffuse_weight` | `base_weight` | `base_color_weight` | `diffuseColorAmount` |
| `metallic` | `baseMetalness` | `metalness` | —（联合近似） | `refl_metalness` | `base_metalness` | `metalness` | `metalness` |
| `roughness` | `baseDiffuseRoughness` | `diffuseRoughness` | `diffuseRoughness` | `diffuse_roughness` | `base_diffuse_roughness` | `diffuse_roughness` | `roughnessAmount` |
| `specularWeight` | `specularWeight` | `specular` | — | `refl_weight` | `specular_weight` | `refl_weight` | `reflectionColorAmount` |
| `specularColor` | `specularColor` | `specularColor` | — | `refl_color` | `specular_color` | `refl_color` | `reflectionColor` |
| `specularRoughness` | `specularRoughness` | `specularRoughness` | `specularRoughness` | `refl_roughness` | `specular_roughness` | `refl_roughness` | `reflectionGlossiness` * |
| `specularAnisotropy` | `specularRoughnessAnisotropy` | `specularAnisotropy` | `specularAnisotropy` | `refl_aniso` | `specular_roughness_anisotropy` | `refl_aniso` | `anisotropy` |
| `ior` | `specularIOR` | `specularIOR` | `specularIor` | `refl_ior` | `specular_ior` | `refl_ior` | `refractionIOR` |

### 4.2 透射与几何通道

| 通用属性 | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `transmissionWeight` | `transmissionWeight` | `transmission` | `refractionGain` | `refr_weight` | `transmission_weight` | `refr_weight` | `refractionColorAmount` |
| `transmissionColor` | `transmissionColor` | `transmissionColor` | `refractionColor` | `refr_color` | `transmission_color` | `refr_color` | `refractionColor` |
| `opacity` | `geometryOpacity` | `opacity` | `presence` | `opacity_color` | `geometry_opacity` | `opacity_color` | `opacityMap` |
| `thinWalled` | `geometryThinWalled` | `thinWalled` | `thinGlass` | `refr_thin_walled` | `geometry_thin_walled` | `refr_thin_walled` | `refrThinWalled` |

### 4.3 次表面、清漆与绒毛通道

| 通用属性 | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `subsurfaceWeight` | `subsurfaceWeight` | `subsurface` | `subsurfaceGain` | `ms_amount` | `subsurface_weight` | `ms_amount` | `translucencyAmount` |
| `subsurfaceColor` | `subsurfaceColor` | `subsurfaceColor` | `subsurfaceColor` | `ms_color0` | `subsurface_color` | `ms_color` | `translucencyColor` |
| `subsurfaceRadius` | `subsurfaceRadius` | `subsurfaceRadius` | — | `ms_radius0` | `subsurface_radius` | `ms_radius` | — |
| `subsurfaceScale` | `subsurfaceRadiusScale` | `subsurfaceScale` | — | `ms_radius_scale` | `subsurface_radius_scale` | `ms_radius_scale` | — |
| `coatWeight` | `coatWeight` | `coat` | — | `coat_weight` | `coat_weight` | `coat_weight` | `coatColorAmount` |
| `coatColor` | `coatColor` | `coatColor` | — | `coat_color` | `coat_color` | `coat_color` | `coatColor` |
| `coatRoughness` | `coatRoughness` | `coatRoughness` | `clearcoatRoughness` | `coat_roughness` | `coat_roughness` | `coat_roughness` | `coatGlossiness` * |
| `coatIor` | `coatIOR` | `coatIOR` | — | `coat_ior` | `coat_ior` | `coat_ior` | `coatIor` |
| `fuzzWeight` | `fuzzWeight` | `sheen` | `fuzzGain` | `sheen_weight` | `fuzz_weight` | `sheen_weight` | `sheenColorAmount` |
| `fuzzColor` | `fuzzColor` | `sheenColor` | `fuzzColor` | `sheen_color` | `fuzz_color` | `sheen_color` | `sheenColor` |
| `fuzzRoughness` | `fuzzRoughness` | `sheenRoughness` | — | `sheen_roughness` | `fuzz_roughness` | `sheen_roughness` | `sheenGlossiness` * |

### 4.4 自发光与置换通道

| 通用属性 | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `emissionWeight` | `emissionLuminance` | `emission` | `glowGain` | `emission_weight` | `emission_luminance` | `emission_weight` | —（折叠） |
| `emissionColor` | `emissionColor` | `emissionColor` | `glowColor` | `emission_color` | `emission_color` | `emission_color` | `illumColor` |
| `displacementScale` | `scale` | `scale` | `dispAmount` | `scale` | `scale` | `scale` | `scale` |
| `displacementTexture` | `displacement` | `displacement` | `dispScalar` | `texMap` | `texMap` | `texMap` | `displacement` |

**自发光除数与倍率。** `material.emission_scale` 定义产生单位线性发光强度所需的原生除数 `D`；独立权重材质 `E = C × W / D`，折叠材质 `E = C / D`，转换倍率 `f = D_target / D_source` 只应用一次，同渲染器不同材质也换算。当前声明：`aiOpenPBRSurface` 读取 `defaultArnoldRenderOptions.nitsPerUnit`（`aiOptions`，节点缺失默认 `1000`），`RedshiftOpenPBRMaterial` 按 `redshiftOptions.enableUnits`（`RedshiftOptions`）开启选 `683`、关闭选 `1000`（节点缺失默认 `683`），其余材质固定 `1`，`VRayMtl` 保留折叠权重。转换只读取实际场景节点或使用已验证默认值并记录来源；已有节点读取失败、属性缺失或值非法时跳过该材质发光写入并记 WARN 与 `issues`，不错误直通，也不初始化设置节点或切换场景单位；每批次共享设置快照，独立转换重新读取，结束或异常清理。典型链路 `aiStandardSurface` 强度 5（Arnold 默认）→ `aiOpenPBRSurface` `5000` → `RedshiftOpenPBRMaterial` 开启 `3415` / 关闭 `5000` → `aiStandardSurface` `5`；高权重不钳制到 1。

`*` VRayMtl 的 `reflectionGlossiness`、`coatGlossiness`、`sheenGlossiness` 存储 glossiness（与 roughness 互为 `1 - x`）。作为源时按 `useRoughness` 判定：`useRoughness=0` 时反转，`useRoughness=1` 时这些属性即 roughness、不反转；`roughnessAmount` 是真实 roughness，不反转。目标 VRayMtl 强制 `useRoughness=1`。

### 4.5 权重、前置条件、反转与限制

**颜色-权重配对。** 配置在 `config/material/common.json` 中声明 7 对：`baseColor/baseColorWeight`、`specularColor/specularWeight`、`transmissionColor/transmissionWeight`、`subsurfaceColor/subsurfaceWeight`、`coatColor/coatWeight`、`fuzzColor/fuzzWeight`、`emissionColor/emissionWeight`。

- 源颜色为纯黑 `(0,0,0)`、无连接，且对应权重静态 `> 0` 时，属性传递前自动把源侧权重视为 `0`；颜色有连接或权重本身有连接时不触发。
- 除目标材质和真正的替换节点（Normal/Bump、Displacement、CC 等）外，Converter 仅允许为有连接的 Glossiness 转 Roughness 新建 `reverse`。禁止为自发光、权重折叠或其他效果补偿新增节点或改写共享上游。常量直接计算，无法准确表达的动态输入保留可用连接并逐材质记录 WARN 和 `issues`。旧节点保留，Builder 原始建链不变。
- **独立权重 ↔ 折叠权重。** 当前只有 VRayMtl 声明 `fold_weight: ["emissionColor"]`，不创建 `multiplyDivide` 或任何辅助节点：
  - 独立颜色+权重 → 折叠颜色：按 `illumColor = emissionColor × emissionWeight × f` 计算。静态值直接相乘，零权重输出黑色（即使颜色有贴图）；颜色有连接且有效权重（`W × f`）为 1 时保留颜色连接并精确传递（含 CC）；其他常量或连接情况保留可用颜色（静态颜色原样写入，或连接颜色直传）并逐材质告警未折叠的权重、未应用的倍率或丢失的动态驱动。无法还原原始独立因子或已静音的贴图。
  - 折叠颜色 → 独立颜色+权重：传递颜色；静态纯黑把目标权重设为 0，其他常量或有接线设为 `f`。无法还原原始权重、原始颜色或已关闭的贴图。
  - 独立 ↔ 独立：保留颜色；静态权重写入 `W × f`（不钳制），动态权重保留连接，`f ≠ 1` 时告警未应用倍率。折叠 ↔ 折叠：静态写入 `C × f`，动态颜色保留连接，`f ≠ 1` 时告警未应用倍率。
  - 两端表示相同或均不折叠则走普通传递，仍应用 `f` 一次。
- **材质级前置条件与反转：**

| 材质类型 | 目标前置条件 | 源反转 | 折叠/限制 |
|---|---|---|---|
| `aiOpenPBRSurface` | 无 | 无 | 无缺失映射；`emission_scale` 读取 Arnold `nitsPerUnit`（默认 1000） |
| `aiStandardSurface` | 无 | 无 | 无缺失映射 |
| `PxrSurface` | 联合金属度模型设置 `specularFresnelMode=0`、`specularModelType=1`、`specularEnergyCompensation=1`，边缘色常量白色；见第五章 | 无 | `metallic` 走联合近似；缺 `specularWeight` / `specularColor` / `coatWeight` / `coatColor` / `coatIor` / `subsurfaceRadius` / `subsurfaceScale` / `fuzzRoughness`；限制消息见下 |
| `RedshiftMaterial` | `refl_brdf=1`、`coat_brdf=1`；metallic 通道设置 `refl_fresnel_mode=2` | 无 | 无缺失映射 |
| `RedshiftOpenPBRMaterial` | 无 | 无 | 无缺失映射；`emission_scale` 按 `enableUnits` 选 683/1000（默认 683） |
| `RedshiftStandardMaterial` | 无 | 无 | 无缺失映射 |
| `VRayMtl` | `useRoughness=1`、`reflectionColor=(1,1,1)`；SSS 权重或 Builder SSS 通道设置 `translucencyMode=6` | `useRoughness=0` 时反转 `specularRoughness` / `coatRoughness` / `fuzzRoughness` | `fold_weight: emissionColor`（无 `multiplyDivide`；动态权重/不可缩放连接保留颜色并告警）；缺 `emissionWeight`、`subsurfaceRadius`、`subsurfaceScale`；不修改 `sssOn`，不创建 FastSSS 材质 |

- **限制消息 (`limitations`)。** 仅两端映射有差异时报告；关闭时每批记一次提示，启用/有连接/即将丢失时按材质 WARN：V-Ray `subsurface` 的 `subsurfaceRadius`/`subsurfaceScale` 消息为 `Limited SSS support. Review scattering settings.`；PxrSurface `subsurface` 的 `subsurfaceRadius`/`subsurfaceScale` 为 `Review mean free path and scene units.`，`fuzz` 的 `fuzzRoughness` 为 `Cone angle and roughness are not interchangeable.`。这些缺失参数不会中转，目标使用材质默认值或保持目标默认值。
- **未映射源值。** 目标无该映射且不属于上述声明限制时，非零标量、非黑颜色或有连接的源值记 `no target mapping; source value omitted`（WARN `issues`）；声明限制的属性另按限制消息处理，不重复为普通缺失映射。PxrSurface 联合路径中，对特定条件下可视为中性的源值（例如 `specularColor` 为白色、`specularWeight` 为 1，或 `coatWeight=0` 时的 `coatColor`/`coatIor`）不会误报缺失映射。
- **值规则。** 标量/颜色直接复制；非有限标量（NaN/Inf）拒写并记 WARN `issues`；目标属性为 `float3`/`double3` 时标量按 `(v,v,v)` 广播；颜色写入目标 float 失败时回退取第一个通道；颜色/标量写入失败记 WARN，不静默。循环跳过 `normal_bump`、`displacementScale`、`displacementTexture`，它们由专门模块处理。
- V-Ray 的 `useRoughness=0` 时，反射、涂层和 Sheen 的 Glossiness 常量按 `1 - x` 换算，有连接时在目标插槽前各接一个 `reverse`。`useRoughness=1` 时直传，漫反射粗糙度不反转。
- **各向异性符号。** Arnold（`specularRoughnessAnisotropy`/`specularAnisotropy`）与 RedshiftOpenPBR 为无符号 `[0,1]`；V-Ray 与 RedshiftMaterial 为有符号 `[-1,1]`。负值源转到无符号目标按非关键失败记 WARN `issues`，方向信息丢失；`rotation` 在所有材质间均不参与转换。

### 4.6 Alpha Is Luminance 策略

| 渲染器 | `alpha_is_luminance` | 行为 |
|---|---|---|
| Arnold | `true`（默认） | 转换成功且 SG 接线完成后，按目标材质实际映射属性递归追踪上游，发现使用 `outAlpha` 时把源纹理 `file.alphaIsLuminance` 设为开启；跳过 `opacity`、`displacementScale`、`displacementTexture` 通道。 |
| Maya | `true`（默认） | 无材质目标，策略不触发。 |
| Redshift | `false` | 扫描前记 DEBUG 跳过，不计 `issues`。 |
| RenderMan | `false` | 扫描前记 DEBUG 跳过，不计 `issues`；此外从声明 `metallic_model` 的源材质跨渲染器导出时也完全跳过该修正（记 DEBUG），以保护共享源 `file` 节点。 |
| V-Ray | `true`（默认） | 同 Arnold 策略。 |

追踪只沿入向连接向上游进行（深度上限 10），不沿下游扩散到无关材质。开启成功逐节点记 INFO，原本已开启记 DEBUG，均不计 `issues`；属性被锁定或由连接驱动而无法开启时记 WARN 并计入 `issues`，材质仍视为成功。工具不解锁或断开连接。该操作会修改共享 `file` 节点，可能影响其他使用其 `outAlpha` 的材质；且仅在材质转换和全部 SG 接线成功后执行，快照失败或提交失败时保持原值。

## 五、金属度兼容性

`metallic` 的兼容性按直接映射、常量近似、贴图近似和反向推断四类机制说明。联合模型的公式、精确字段与完整拒绝规则见[金属度](../reference/CONVERSION_zh.md#metallic)（[English](../reference/CONVERSION.md#metallic)）。联合路径不创建算术、预转换、`PxrMetallicWorkflow`、`PxrArithmetic`、`PxrMix`、补偿或辅助节点，只写目标材质属性并连接已有插槽，不修改源 `file` 节点及其设置或共享上游属性。

### 5.1 直接映射

| 材质类型 | `metallic` 行为 |
|---|---|
| `aiOpenPBRSurface` | `baseMetalness` 直接传递 |
| `aiStandardSurface` | `metalness` 直接传递 |
| `PxrSurface` | 无直接金属度属性；由配置的 `metallic_model` 走 5.2–5.4 的联合路径，所有近似、损失与被拒绝推断记 WARN `issues` |
| `RedshiftMaterial` | `refl_metalness` 直接传递；metallic 映射前置条件 `refl_fresnel_mode=2`（失败关键） |
| `RedshiftOpenPBRMaterial` | `base_metalness` 直接传递 |
| `RedshiftStandardMaterial` | `metalness` 直接传递 |
| `VRayMtl` | `metalness` 直接传递 |

其余材质的直接映射无额外条件；`PxrSurface` 没有直接属性，改用 `PxrSurface.json` 中配置的 `metallic_model` 联合路径。

### 5.2 常量近似

- 模型使用配置的 Artistic Fresnel 模式、模型、能量补偿值和常量白色边缘色，将常量金属度 `m`、基色 `C` 和基色权重 `B` 写入目标材质属性；常量 `m` 超出 `[0,1]` 时夹紧并告警。每次近似都记 WARN issue，说明 Artistic Fresnel 参数映射是近似且必须复核渲染。
- `m=1` 时 `B` 不可观测（漫反射增益为 0）；`m` 接近 1 时反向推断不稳定；`C` 接近 `f0` 时正面反射失去独立辨识能力；仅凭 `diffuseGain=0` 不能判定纯金属。
- `baseColor` 为连接贴图且 `0 < m < 1` 时，正面反射改用基色线性化整图均值代替逐像素混合，局部反射纹理丢失且估计静态；均值不可读时回退常量 `f0` 并告警。
- `baseColorWeight` 有连接时：`m=0` 直接连接；`m=1` 因漫反射增益为 0 不可观测，断开并告警；中间 `m` 用线性化贴图均值乘 `(1 − m)` 替代并告警；权重不可读或非法时按 `B=1` 告警。
- 非中性的 `opacity`、`transmissionWeight`、`coatWeight` 额外告警不等价：镂空 `presence` 与 RGB 不透明度可能不同、玻璃反射与折射使用独立控制、独立清漆权重无法表示。
- `baseColorWeight` 或 `metallic` 上游有 CC 时不做近似并上报；`baseColor` 上游 CC 链先按 CC 规则迁移，再作为基色链同时供给两个 lobe。

### 5.3 贴图近似

只有满足以下条件的静态金属度贴图参与统计：非交错 PNG（1 位/8 位灰度或 8 位 RGB），拒绝 `tRNS`、动画 `acTL` 及其他 PNG 格式和其他图片格式；像素数不超过 4096 × 4096，单张编码文件与解码扫描行各不超过 64 MiB；路径为绝对路径；`file` 的 `invert`、`useFrameExtension`、`uvTilingMode`、`alphaGain`、`alphaOffset`、`colorGain`、`colorOffset` 均为中性且 `fileTextureName`、`colorSpace`、`alphaIsLuminance` 不受驱动；`colorSpace` 识别为 sRGB 类、Raw 类、`ACEScg` 或 `scene-linear rec.709-srgb`。sRGB 先线性化再求均值，不做色域转换；均值为整图算术平均、不按 UV 面积加权；统计缓存只限单次转换或批次，修改贴图后必须重新转换。

- **直接透明度路径：**仅当金属度插槽是已验证的 Raw 单通道灰度 `file.outColorR`、同节点 `outTransparencyR` 被统计识别为反值、且 `baseColorWeight` 为常量 1。基色同时用于漫反射与正面反射、`outTransparencyR` 驱动漫反射增益，指数按线性均值与配置的 `split` 在 `metal_power` / `mixed_power` 间选择（公式见[金属度](../reference/CONVERSION_zh.md#metallic)）。源 `file` 不被修改。`outTransparencyR` 是 Maya 的 `1 − alpha`，只在 Alpha 等于金属度时有效；打包 RGBA 反例中 Alpha 可保持不变，因此不能普遍假设该关系。每次使用都记 WARN issue，说明低金属度区域过反射基色、局部混合与逐像素反射不可得、无 Rec.709 到 ACEScg 等色域补偿、统计静态以及指数来自有限样本。
- **常量均值回退：**贴图不可读或格式不支持、插槽不是已验证 Raw 单通道 `outColorR`、或 `baseColorWeight` 不是常量 1 时，不连接 `outTransparencyR`，改用其均值的常量近似，并告警空间金属度、局部反射响应和贴图实时性损失；不可读贴图按保守 `m=0` 处理。共享 `file` 节点从不修改。

### 5.4 反向推断

- 读取源材质配置的模型开关、边缘色、指数、基色、正面反射和权重控制；要求开关与模型常量一致、边缘色常量白色、指数为常量，否则拒绝推断并记 WARN issue，目标不会收到未经验证的金属度。
- **常量族：**由指数在配置参数族内提取候选 `m`，并用面颜色、基色、漫反射增益与贴图均值交叉校验；恢复 `B` 的公式见[金属度](../reference/CONVERSION_zh.md#metallic)。`m=1` 时 `B` 不可观测，按 `B=1` 还原并告警；`diffuseGain=0` 且 `m<1` 时还原 `B=0` 并警告零增益不是 `m=1` 的证据；`C` 接近 `f0` 时告警缺少独立证据；`m` 接近 1 时告警恢复病态；分量不一致或残余超差则拒绝。没有历史标记，手工搭建但符合公式的材质无法区分，匹配时仍告警。
- **贴图族：**验证 `baseColorWeight` 连接确为反向透明度插槽、指数匹配贴图均值分支、正面反射与基色连接或常量一致，然后还原规范 `node.outColorR` 为金属度、还原基色并将基色权重设为 1。总警告原始金属度输出通道无法唯一恢复（例如 G、Alpha 与 R 都可能映射到同一反向透明度插槽）、需复核采用的规范通道、共享文件保持不变以及正向近似损失仍存在。
- 任一项检查不匹配或被拒绝时不推断金属度值，只记 WARN issue，绝不猜测写入。

### 5.5 在 Builder 中的行为

`PxrSurface` 自动出现在 Material Builder 目标列表中。Builder 正常构建基色链；提供 metallic 贴图时创建未开启 `alphaIsLuminance` 的 `file` 节点并以 `outColorR` 参与同一模型（未提供时默认 `m=0`，不经过 ramp）；所有近似与损失写入 `last_build_issues` / `BuildResult.issues`。Batch Builder 复用单批次的贴图统计缓存并在批次结束清理。

### 5.6 验证与未验证边界

正式转换器验收与七套 ambientCG 参考渲染记录见第十二章及 [Material verification](../verification/MATERIALS.md)（[简体中文](../verification/MATERIALS_zh.md)）。`split` 分界与 `metal_power` / `mixed_power` 指数来自有限样本拟合（已观测均值约 `0.50–0.61` 与约 `0.94–1`），不能当作通用物理标定；不声称外推低金属度、UDIM、动画贴图、任意贴图通道、独立变化的 Alpha、带符号输入或其他照明。参考渲染中的 `m=0.5` 是唯一实测的中间常量金属度样本，且部分参考由正式转换器之外的脚本产生。

## 六、凹凸、法线与置换

### 6.1 凹凸与法线

| 项目 | Arnold | Maya | Redshift | RenderMan | V-Ray |
|---|---|---|---|---|---|
| Bump 节点 | `aiBump2d`（独立） | `bump2d`（共享） | `RedshiftBumpMap`（共享） | `PxrBump`（独立） | `VRayMtl` 内嵌属性（无独立节点） |
| Normal 节点 | `aiNormalMap`（独立） | `bump2d`（共享） | `RedshiftBumpMap`（共享）；另识别旧 `RedshiftNormalMap` | `PxrNormalMap`（独立） | `VRayMtl` 内嵌属性 |
| 模式判定 | 节点类型直接区分 bump / normal | `bumpInterp`: `0` bump，`1` 切线法线，`2` 物体法线 | `inputType`: `0` bump，`1` 切线法线，`2` 物体法线 | 节点类型区分；`PxrNormalMap.orientation=0` | `bumpMapType`: `0` bump，`1` 切线法线，`2` 物体法线 |
| Bump / Normal 输入属性 | `bumpMap` / `input` | `bumpValue` / `bumpValue` | `input` / `input` | `inputBump` / `inputRGB` | `bumpMap` / `bumpMap` |
| Bump / Normal Scale 属性 | `bumpHeight` / `strength` | `bumpDepth` / `bumpDepth` | `scale` / `scale`（旧法线额外节点用 `scale`） | `scale` / `bumpScale` | `bumpMult` / `bumpMult` |
| 默认 Scale | bump `0.1`；normal `1.0` | 同左 | 同左 | 同左 | 同左 |
| Builder 纹理来源 | bump `outAlpha`；normal `outColor` | bump `outAlpha`；normal `outColor` | bump `outColor`；normal `outColor` | bump `outAlpha`；normal `outColor` | bump `outColor`；normal `outColor` |
| 法线空间 | 仅切线（未声明空间开关） | 切线 / 物体 | 切线 / 物体 | 仅切线（`orientation=0`；仅声明的值为切线） | 切线 / 物体 |
| Builder 默认空间 | 切线 | —（无材质目标） | 切线 | 切线 | 切线 |

条件与边界：

- **跨渲染器识别：** 按实际连接的 bump/normal 节点类型选择配置，共享类型再按模式区分；连接在 Arnold 材质上的 Maya `bump2d` 会被正确识别并按 Maya 配置读取。Builder 的 bump/normal 模式由 `channel_options` 推导，缺省 normal；Builder 只构建切线空间法线，不提供空间切换。
- **物体空间降级：** 源为物体空间法线而目标为 Arnold 或 RenderMan（不支持物体空间开关）时，记 WARN issue 并让目标使用默认切线空间，不静默保证保留；目标为 Maya / Redshift / V-Ray 时保留物体空间与开关值。
- **缺少输入：** 源 bump/normal 缺少可用输入连接时记 WARN issue `check embedded texture paths`，不是静默跳过。旧 `RedshiftNormalMap.tex0` 为空时跳过；非空时读取内嵌路径，复用旧节点已连 `place2dTexture`（否则创建 `p2d_{节点名}`）并补建 `file`（`tex_{节点名}`）以 `file.file_source` 作为通用输入。
- **Redshift 旧 Normal Map：** 只支持读取并物化 `tex0` 路径与法线模式；不搬运 `repeats`、`wrap`、`uvSet`、`flipY`、`unbiasedNormalMap`，不设置色彩空间；旧节点法线默认切线空间。物化时创建 `file` 或写 `fileTextureName` 或任一 `p2d → file` 连接失败为 ERROR 并让整个材质转换失败；新建节点保留。同渲染器复用按实际节点类型选择输出（旧节点 `outDisplacementVector`）。
- **V-Ray 内嵌：** 材质内嵌 ↔ 独立节点互转时，独立→内嵌把值/模式/输入写入目标材质 `bumpMap` / `bumpMult` / `bumpMapType`，旧节点保留；内嵌→独立创建目标节点（`aiBump2d` / `bump2d` / `RedshiftBumpMap` / `PxrBump` 等）。
- **Builder：** bump/normal 不受完整链切换影响；使用 `bumpNormal.json` 对应配置、默认 Scale 与切线模式，V-Ray 写入材质内嵌属性；缺少灯光配置、缺少目标属性或连接失败都记入构建结果 `issues`，不静默跳过。

### 6.2 置换

置换挂在 shading engine 上，不在材质属性传递循环内。每个材质驱动的全部 SG 逐一转换；共享同一源置换插槽与 Scale 的 SG 复用同一目标置换节点，各自不同的置换分别转换。

| 项目 | Arnold | Maya | Redshift | RenderMan | V-Ray |
|---|---|---|---|---|---|
| 置换节点 | 原生 `displacementShader` | `displacementShader`（原生） | `RedshiftDisplacement` | `PxrDisplace`（真实节点） | 原生 `displacementShader` |
| 纹理属性 | `displacement` | `displacement` | `texMap` | `dispScalar`（标量） | `displacement` |
| Scale 属性 | `scale` | `scale` | `scale` | `dispAmount` | `scale` |
| 输出属性（配置，回退顺序另计） | `displacement` | `displacement` | `out` | `outColor` | `displacement` |
| Builder 纹理来源（直连 / 完整链） | `outAlpha` / `outAlpha` | —（无材质） | `outAlpha` / `outColor` | `outAlpha` / `outAlpha` | `outAlpha` / `outAlpha` |
| 默认 SG 置换槽 | `displacementShader` | `displacementShader` | `displacementShader` | `rman__displacement` | `displacementShader` |

条件与边界：

- **输出回退：** 创建目标置换节点后按配置输出优先尝试，再依次回退 `outDisplacement`、`out`、`outColor`；无可用输出为关键失败。Scale 写入失败为非关键 WARN issue，目标保留节点默认值。
- **原生 ↔ 原生：** Arnold 与 V-Ray 都使用原生 `displacementShader` 时跳过节点转换（不创建节点），若两端槽位不一致则记 WARN issue；其他源到 Arnold/V-Ray 会创建新的原生 `displacementShader` 节点。
- **RenderMan 标量路径：** 转入 `PxrDisplace` 时把源纹理经 `smart_connect` 连到标量 `dispScalar`（可回退 `outColor` / `outAlpha`），写 `dispAmount`，输出 `outColor` 连到 `rman__displacement`（或存在时的专用槽）。`PxrSurface.json` 声明 `vector_inputs: ["dispVector", "modelDispVector"]`；源 `PxrDisplace` 的向量输入有连接或非零时记 WARN issue `vector displacement omitted; only scalar displacement is supported`，只传递标量路径。
- **专用插槽与事务：** RenderMan 专用槽缺失时回退标准槽。目标置换槽已有无关节点连接时，在任何 SG 改接前以 `refusing to overwrite ... connected to unrelated node ...` 关键失败并保持原场景。旧源置换位于不同槽位时，只在新连接提交后断开属于被转换源置换节点的链接。有效源置换无法转换（目标无置换配置，或槽位不同）记 WARN issue。
- **外来模式与失败：** 转入非 RenderMan 目标时，若源置换纹理上游匹配 RenderMan `native_patterns`，记 WARN 并跳过该 SG 的置换转换；历史查询失败为关键失败。源置换槽读取失败、节点创建失败、纹理连接失败、目标槽无关冲突为关键失败；无纹理的源置换节点跳过并记日志，不创建空节点替代。
- **Builder：** `displacementTexture` 的简单链直连 `file.file_source` 到置换输入，完整链先经 `layeredTexture` 再连置换输入；目标 SG 使用配置的置换槽，专用槽缺失时回退标准槽并记 WARN；缺置换配置或连接失败记 `issues`。

## 七、Material Builder 与 Batch Builder 兼容性

### 7.1 逐通道构建支持

下表以通道为行、7 种材质为列，说明 Material Builder 构建该通道时的行为。`直传` 指创建的 `file` 节点按目标映射连到材质属性（或经完整链/节点封装）；`近似` 指金属度模型；`未映射` 指配置缺少该通用属性映射，记为构建 issue 并跳过，不静默成功。

| Builder 通道（通用属性） | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| BaseColor (`baseColor`) | 直传 | 直传 | 直传（与金属度模型联动） | 直传 | 直传 | 直传 | 直传 |
| Transmission (`transmissionColor`) | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 |
| Reflection (`specularColor`) | 直传 | 直传 | 未映射 issue | 直传 | 直传 | 直传 | 直传 |
| Sheen (`fuzzColor`) | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 |
| SSS (`subsurfaceColor`) | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 | 直传（`translucencyMode=6`） |
| Emission (`emissionColor`) | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 | 直传（无独立权重属性） |
| Roughness / Glossiness (`specularRoughness`) | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 |
| Metallic (`metallic`) | 直传 | 直传 | 近似（模型；缺贴图默认 `m=0`） | 直传 | 直传 | 直传 | 直传 |
| Opacity (`opacity`) | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 |
| Normal / Bump (`normal_bump`) | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 | 直传 |
| Displacement (`displacementTexture`) | 直传 | 直传 | 直传（`PxrDisplace`） | 直传 | 直传 | 直传 | 直传 |

补充规则：

- **完整链与简单链：** `Use Full Builder Pipeline`（默认开启）与 `use_full_chain` 参数影响如下；关闭后全部改为直接连接：
  - **颜色通道**（BaseColor、Transmission、Reflection、Sheen、SSS、Emission）：开启时先创建目标渲染器的默认 CC 节点，再经 3 层 `layeredTexture` 连到材质属性；`file.outColor → CC 输入 → CC 输出 → layeredTexture.inputs[1].color → layered.outColor → 材质`。目标没有 CC 配置时退化为直接连接。关闭时为 `file.outColor → 材质属性`。
  - **Roughness / Glossiness：** 开启时创建并配置 `ramp`（停靠点来自 `config/builder_naming.json` 的 `ramp_stops`，`file.outAlpha → ramp.vCoord → ramp.outAlpha/outColor → 材质`）；关闭时直接 `smart_connect(file.outAlpha → 材质，失败回退 outColor)`。只有 `specularRoughness` 使用 ramp。
  - **Metallic / Opacity：** 恒为直接连接，不经过 ramp；Metallic 在声明 `metallic_model` 的材质上由模型接管，不再走普通直连。
  - **Displacement：** 开启时经 2 层 `layeredTexture` 再连置换节点输入；关闭时直接 `smart_connect(file.file_source → 置换节点输入)`。对于 RenderMan，完整链连接 `layeredTexture.outAlpha` 到 `PxrDisplace.dispScalar`，输出 `outColor` 连同到 `rman__displacement`/回退槽。
  - **Normal / Bump：** 不受完整链开关影响，按渲染器 bumpNormal 配置创建节点（V-Ray 为材质内嵌属性）。
- **命名与节点：** 节点名按 `config/builder_naming.json` 前缀/后缀生成（材质 `M_`，`p2d_`，`file` 前缀 `tex_`、`layered` `lyr_`、`ramp_`、CC `cc_`、bump `bump_`、nrm `nrm_`、disp `disp_` 等）；Builder 只创建 Maya `file` + `place2dTexture` 纹理链，不创建渲染器自带纹理节点。每个 `file` 节点都连接配置的 p2d 属性；`is_alpha` 通道（roughness、metallic 普通直连、opacity、bump、displacement）开启 `file.alphaIsLuminance`，颜色文件与 normal 文件不开启；PxrSurface 金属度贴图文件也不开启。
- **Builder 前置条件：** 材质级前置条件失败时（写入失败等）整个材质构建抛出失败；逐通道 `builder_prerequisites` 当前为 V-Ray SSS 设置 `translucencyMode=6`，失败只记 issue 并继续材质其余部分。插件缺失或加载失败会终止构建。
- **问题上报：** 未知/不支持的输入通道记 `<channel>: unsupported builder channel`；有输入但缺目标映射记 `<common_attr>: no target attribute mapping`；缺 bump/normal 或置换配置、ramp 停靠点配置/写入失败、贴图连接失败、metallic 输入未被模型消费等均写入 `last_build_issues` / `BuildResult.issues`。`BuildResult` 区分 `built` 与 `issues`；批量中单个材质抛错被隔离到该材质结果，前面成功材质保留，整批一个 Undo chunk。
- **QSS：** 可选的快速选择集命名为 `QS_<材质名>`，包含本次构建的节点。构建本身在一次 Undo chunk 内。
- **验证边界：** 逐通道支持来自当前配置与代码路径；Builder 实景测试主要验证通道拓扑、贴图连接、场景槽位、构建问题和撤销，不构成对所有材质 × 所有通道的渲染外观验收。

### 7.2 Batch Builder 纹理扫描兼容性

Batch Builder 使用 `config/texture_channels.json` 解析文件名并映射到通用属性：

| 扫描通道 | 类型 | 映射通用属性 | 特殊规则 |
|---|---|---|---|
| BaseColor | color | `baseColor` | — |
| Bump | bump | `normal_bump` | 与 Normal 冲突时 Normal 优先级高 |
| Displacement | displacement | `displacementTexture` | 可映射 PxrDisplace 标量输入 |
| Emission | color | `emissionColor` | — |
| Glossiness | float | `specularRoughness` | `invert: true`（启用反相） |
| Metallic | float | `metallic` | 在 PxrSurface 走金属度模型 |
| Normal | normal | `normal_bump` | `priority: 1` |
| Opacity | float | `opacity` | — |
| Reflection | color | `specularColor` | 在 PxrSurface 未映射，构建时记 issue |
| Roughness | float | `specularRoughness` | `priority: 1`（优先于 Glossiness） |
| ScatteringColor | color | `subsurfaceColor` | 与 TranslucencyColor 同属 SSS |
| SheenColor | color | `fuzzColor` | — |
| TranslucencyColor | color | `subsurfaceColor` | 与 ScatteringColor 同属 SSS |
| Transmission | color | `transmissionColor` | — |

扫描与匹配边界：

- 支持扩展名来自配置：`.png`、`.jpg`、`.jpeg`、`.exr`、`.tif`、`.tiff`、`.tx`、`.hdr`；不读取图片元数据，只用文件名。忽略关键词：`preview`、`thumb`、`demo`、`render`、`swatch`、`teaser`、`gross`、`hires`、`flat`、`clay`、`sphere`、`cube`、`donut`、`icon`、`logo`。
- 别名不区分大小写；长别名优先；支持完整 token、`别名+数字`（`nrm16`→`nrm`、`rough4k`→`rough`）及长词跨下划线匹配；短词（≤3 字符）仅按完整 token 匹配，无内置单字母表。单字母等写进 Custom Channel Names 后是普通别名，任意位置生效，但没有防误报保护。
- 目录级共有关键词：同一目录 ≥3 个文件中，出现于 ≥60% 文件的别名 token 视为整套后缀并忽略；忽略后无文件能解析出通道则目录回退原行为。该判定与 Custom Channel Names 的手动 Ignore 共同作用。
- Custom Channel Names 只存在于会话、不落盘；填写某通道别名会替换该通道默认别名，空行沿用配置；`Ignore` 中的 token 永不作为通道标记并从材质名剔除；该设置通过共享 `ConfigLoader` 同时作用于 Batch Builder 与 Colorspace。
- 位深/分辨率分组、Standalone bit-depth tokens、Include Subfolders、Separate by Directory、Group Resolution Variants、编辑/忽略/恢复/重命名与冲突跳过是扫描阶段行为；冲突按 `(位深/分辨率, priority, 文件名字典序)` 选择，不读取图像信息。UI 细节见 [User guide](USER_GUIDE.md)（[简体中文](USER_GUIDE_zh.md)）。

## 八、颜色校正（CC）兼容性

### 8.1 CC 节点、模式与输出

| 项目 | Arnold | Maya | Redshift | RenderMan | V-Ray |
|---|---|---|---|---|---|
| 节点类型 | `aiColorCorrect` | `colorCorrect` | `RedshiftColorCorrection` | `PxrColorCorrect` | `VRayColorCorrection` |
| 插件 | `mtoa` | `lookdevKit` | `redshift4maya` | `RenderMan_for_Maya` | `vrayformaya` |
| 主输入 / 主输出 | `input` / `outColor` | `inColor` / `outColor` | `input` / `outColor` | `inputRGB` / `resultRGB` | `texture_map` / `outColor` |
| 输入遮罩 | 无 | 无 | 无 | `inputMask`：必须存在、未受驱动、可读且等于 `1.0`；否则 `unsupported_mask` 关键失败 | 无 |
| `output_roles` | `red/green/blue/alpha` → `outColorR/G/B/outAlpha` | 同 Arnold | `red/green/blue` → `outColorR/G/B`（无 Alpha） | `red/green/blue` → `resultR/G/B`（无 Alpha） | `red/green/blue/alpha` → `outColorR/G/B/outAlpha` |
| 可识别源模式 | `default` | `default` | `default`（`xsiMode=false, updatedMode=false`）；`updated`（`false/true`）；`xsiMode=true` 不匹配 | `default` | `standard`（`lightness_mode=0`）；`advanced_gain`（`1` + `adv_exposure_mode=0`）；`advanced_fstops`（`1` + `adv_exposure_mode=1`）；`advanced_printer`（`2`，不支持） |
| 作为目标时的模式 | `default` | `default` | 仅 `default` | `default` | 按 `target_modes` 顺序：`advanced_gain`、`standard`；`advanced_fstops` 仅源侧；`advanced_printer` 不支持 |
| 目标模式失败 | 模式配置/选择失败、开关写入/回读/验证失败均为关键失败；源模式缺失/受驱动/读失败/无匹配/歧义/不支持模式为 WARN `issues`，不猜测参数但仍创建目标 CC 并接线 | 同左 | 同左 | 同左 | 同左 |

目标模式选择规则：完整覆盖全部非中性参数的模式优先；否则选可表示参数最多者；平手按 `target_modes` 顺序。算法族必须相同且非 `unknown`；线性对比度需要 pivot 与目标 `fixed_pivot` 匹配或目标可写 `contrast_pivot`；归一化幂曲线对比度要求正 pivot（RenderMan 还要求通用对比度 ≥0.01，V-Ray `advanced_gain` 要求 `gamma=1.0` 中性且对比度 ≥0.01）。`range` 约束原生属性原始值，`accepts` 约束解码后的通用值；`writable: false` 的映射源侧只报告、目标侧不写；没有归一化幂曲线编码的旧式 `algorithm: "power"` 也仍是近似/仅检测。`derived` 输出与主映射一起编码；带 `derived` 的映射在源侧读取并校验其链接派生属性，缺失、受驱动、读失败或不一致令该参数失败并记 WARN。`target_only` 映射不在源侧读取。

Maya 没有对应材质目标，因此 `colorCorrect` 仅作为源 CC 识别（且所有参数 `writable: false`，只检测/报告），不会成为材质转换的目标 CC。

### 8.2 通用参数支持矩阵

下表列出每个通用参数的支持方式。`writable` 默认为 true，除非标明仅检测；任何被 `accepts`、算法族、范围或 `requires` 拒绝的非中性值（源侧或目标侧）都记 WARN `issues`，保留其他可表示参数与接线。

| 通用参数 | Arnold `aiColorCorrect` | Maya `colorCorrect` | Redshift `RedshiftColorCorrection` | RenderMan `PxrColorCorrect` | V-Ray `VRayColorCorrection` |
|---|---|---|---|---|---|
| `gain` | 可写：`multiply`（identity RGB）与/或 `exposure`（`pow2_stops`）；源侧两项相乘，目标写一条精确路径并把另一条重置为中性。 | 仅检测：`valGain` 广播 float，`range ≥0`，`writable: false`。 | `default`：`level` 广播 float，可写，配置未声明 `range`/`accepts`；`updated`（仅源）：`level` 有 `accepts range ≥0`，`updated` 不是目标模式。 | 可写：`rgbGain` 统一 RGB（`accepts range ≥0`）与/或 `exposure`；源侧两项相乘，目标只写一条并重置另一条；两者均要求统一 RGB 或标量。 | `standard`：未映射（报 `not_mapped`）；`advanced_gain`：`adv_brightness` 广播 float，`range [-10,10]`，受 Gamma 组合守卫约束；`advanced_fstops`（仅源）：`adv_brightness` 为 `pow2_stops`，`range [-10,10]`。 |
| `offset` | 可写：`add` identity RGB，无范围限制。 | 仅检测：`colOffset` identity RGB，`writable: false`。 | 未映射（配置无 offset 参数）。 | 可写：`outputMin` 统一 RGB，`accepts range ≥0`；链接派生 `outputMax`（`shift_rgb`，`outputMax = outputMin + 1`）；源侧派生属性缺失/不一致令参数失败并 WARN。 | `standard`：`brightness` 广播 float，`range [-1,1]`；`advanced_gain` / `advanced_fstops`：`adv_offset` 广播 float，`range [-2,2]`；Gamma 组合要求 `offset=0`。 |
| `gamma` | 条件可写：`gamma` identity float，`range ≥0`；`accepts.values=[1.5,2.0]` 且要求 `gain ∈ {1,1.25,2}`、`saturation=1`、`offset=0`、`contrast=1`、`hue=0`；不满足记 `out_of_scope` / `unsupported_combination` 并跳过。 | 未映射。 | `default`：`gamma` `range [0,100]`，`writable: false`（仅检测）；`updated`（仅源，不是目标）：`range [0,100]`、`accepts.values=[1.5,2.0]` 且要求 `Level ∈ {1,1.25,2}`，可见组合可传出。 | 可写：`gamma` 统一 RGB 标量 `uniform_rgb_float`，`range ≥0`；非统一 RGB 向量或 `gamma≤0` 报 WARN。 | `standard`：未映射；`advanced_gain`：`adv_contrast` identity float `range ≥0.01`、`target_only: true`、`accepts.values=[1.5,2.0]` 且要求 `gain ∈ {1,1.25,2}`、`offset=0`；派生 `adv_base=1`、`adv_brightness=gain^gamma`；`advanced_fstops` 未映射。 |
| `contrast` 与 `contrast_pivot` | 可写：`contrast` identity float，算法 `linear`；`contrastPivot` identity float。线性对比度需要可用 pivot，目标固定/动态 pivot 需匹配；来自 `power` 算法的源或 `writable:false` 的源会被拒绝并记 WARN。 | 未映射。 | 仅检测/报告：`contrast` 为 `scale2_float`、线性、`fixed_pivot=0.5`、原生 `range [0,1]`、`writable: false`；`updated` 同样不可写，无动态 pivot 参数。目标永不写入。 | 条件可写：`contrast` 为 `power_contrast_rgb`、算法 `power`、原生 `range [-1,1]`、`accepts range ≥0.01`；`contrastPivot` 为统一 RGB 标量；幂曲线要求 `contrast_pivot > 0`，共用 `hsv` 之外的独立对比度/pivot 控件；与 V-Ray `advanced_gain` 在同一守卫下互通。 | `standard`：`contrast` identity float、算法 `linear`、`fixed_pivot=0.5`、`range [0,2]`；源 pivot 必须等于 0.5 才可写。`advanced_gain`：`contrast` 为 `power_contrast_float`、算法 `power`、`range ≥0.01`、`accepts range ≥0.01`、`requires.gamma=1.0`；`adv_base` 由 `parameter_copy` 取 `contrast_pivot`；正 pivot 且满足守卫才写入。Gamma 组合与对比度共用 `adv_contrast`，不能同时占用同一节点。`advanced_fstops`：identity float、算法 `power`、`range ≥0.01`、`writable: false`（仅检测）。 |
| `saturation` | 条件可写：`saturation` identity float，`hsv_scale`，`range ≥0`，`accepts range [0,1]`；仅 `S∈[0,1]` 写入，超出 WARN。 | 仅检测：`satGain` identity float，算法 `unknown`，`range ≥0`，`writable: false`。 | `default`：`saturation` identity float、`hsv_scale`、`range [0,65536]`、`writable: false`（仅检测）；`updated`（仅源，不是目标）：同编码但 `accepts range [0,1]`，已测范围 `S∈[0,1]` 可传出；`S` 越界 WARN。 | 条件可写：`hsv` 向量 y 分量 `hsv_saturation`、算法 `hsv_scale`，`accepts range [0,1]`；颜色属性 `hsv` 的 value（z）分量必须为 1；与色相合并为一次向量写入；非统一 RGB / 非中性 value 报 WARN。 | `standard`：`saturation` 为 `plus_one_float`、`midpoint_scale`、`range [-1,1]`，配置可写，但内置源均为 `hsv_scale` / `unknown`，跨渲染器算法族不匹配而跳过；`advanced_gain` 与 `advanced_fstops`：`plus_one_float`、算法 `unknown`、`range [-1,1]`、`writable: false`（仅检测）。 |
| `hue` | 可写：`hueShift`，`hue_degrees`（每圈 1、中心 0），算法 `hsv_rotation`，无硬范围；非中性可传出。 | 仅检测：`hueShift`，`hue_degrees`（每圈 360、中心 0），`range ≥0`，算法 `unknown`，`writable: false`。 | 仅检测：`hue`，`hue_degrees`（每圈 360、中心 0），`range [0,360]`，`hsv_rotation`，`writable: false`（`default` 与 `updated` 均不可写）。 | 条件可写：`hsv` 向量 x 分量为色相圈数 `hsv_hue_turns`（每圈 360° 的圈数），算法 `hsv_rotation`；与饱和度共享 `hsv`（y=饱和度、z 必须为 1）；非中性 value 报 WARN。 | `standard`：`hue_shift`，`hue_degrees`（周期 360、中心 0），`range [-180,180]`，`hsv_rotation`，可写；`advanced_gain` / `advanced_fstops`：同编码但 `writable: false`（仅检测）；`advanced_printer`：不支持。 |

补充：

- **Hue 编码：** 解码 `度 = (raw - center) × 360 / period`，编码 `raw = center + 度 × period / 360` 并选取范围内最接近中性的代表值；无代表值则不可表示并 WARN。Redshift 两个模式 hue 仅检测；Maya 与 V-Ray advanced 模式也仅检测。
- **复写同一属性：** 同一原生属性被多个精确可写路径贡献（例如 RenderMan `rgbGain`/`exposure` 的增益、V-Ray `advanced_gain` 的 `adv_contrast`）时，先写其他路径的原始中性值再写选中路径；派生组合（`outputMin`/`outputMax`、`adv_contrast`/`adv_base`/`adv_brightness`）一起校验，组合写入/回读失败先尝试恢复，恢复无法确认记 `recovery_failed` 关键失败。
- **`accepts.requires` 依赖：** 源侧明确失败（缺失、读失败、受驱动、非中性且 `writable:false`、被 `accepts` 拒绝、链接派生属性异常）的参数不按中性值处理；引用它的目标参数报 `unsupported_combination` 被阻止；明确中性值、契约有中性值且源模式未声明的参数可按中性值使用。`contrast` 中性时不校验或写 pivot；非中性时动态 pivot 守卫失败阻止对比度写入并同时移除关联 pivot；`fixed_pivot` 使用常量 pivot。
- **算法与范围：** `hsv_scale` ↔ `hsv_scale`、`hsv_rotation` ↔ `hsv_rotation`、线性 ↔ 线性（固定/可写 pivot 满足时）、`power_contrast_rgb` ↔ `power_contrast_float`（同一归一化幂曲线编码，守卫满足时）可写；其他跨族组合（例如 saturation `hsv_scale` → `midpoint_scale`、RenderMan 幂对比度 → Arnold/标准 V-Ray 线性对比度）记 `algorithm_mismatch` / `unsupported_algorithm` / `approximate_rule` 并跳过该参数，保留其他参数与接线。
- **通道输出角色：** 每个相关源 CC 输出插槽（直连/共享下游边、中间节点、最终材质通道、串联 CC 输入）必须解析到目标声明的角色。目标缺少所需角色（例如向 Redshift 或 RenderMan 目标传递 alpha 角色）时，在创建任何目标 CC 或改写连线前以 `output_role_missing` 关键失败中止，不创建目标 CC、源网络保持不变以支持回滚，绝不以 `outColor`/红色分量替代。未声明 `output_roles` 的自定义配置按旧同名输出行为。
- **输入遮罩守卫：** 仅 RenderMan 配置声明 `PxrColorCorrect.inputMask`。作为源时遮罩有连接、缺失、读失败或值不为 1 以 `unsupported_mask` 关键失败，在创建目标 CC/改写连线前中止，保持原网络。

### 8.3 CC 网络替换、共享与事务

- 检测通过 `listHistory` 与上游连接遍历，可发现直连、经过中间节点（`layeredTexture`、`ramp`、`multiplyDivide` 等）、任意深度及串联 CC 的链路。
- **跨渲染器**时为每个发现的源 CC 原地创建并替换为目标 CC：源 CC 有上游输入则转移连接到目标配置输入；无上游连接则读取源常量 RGB（含黑色和 Maya 嵌套 getAttr 形状）写入目标输入并回读验证。输入查询/读取/写入/验证失败为关键失败。目标 CC 接管全部下游信号插槽（含源材质、未选中但共享的消费者、中间节点、下游分支和精确分量输出），断开旧 CC 输入及旧连接，保留旧 CC 和中间节点。不复制 CC/中间节点，不插入补偿/辅助节点。
- **同渲染器**转换直接复用既有 CC 链，不改写网络。
- **共享与复用：** 同批次内共享源 CC 只转换一次并复用于后续材质；同一材质内共享源 CC 只创建一次目标 CC。失败目标 CC 不进入复用缓存；问题按 `(源 CC, 目标渲染器, 参数/开关, 原因码)` 在材质内去重。
- **缓存生命周期：** `begin_material()` 清空材质级问题缓存但保留批次复用；`reset()` / `end_batch()` 清空复用与问题缓存。整批包在单个 Maya Undo chunk 中；每个材质独立开启 CC 边事务，失败时只回滚该材质改写过的 CC 边和旧输入，之前成功材质保留；回滚失败写入 `rollback_failures`、`reason` 与 ERROR 日志。
- **风险提示：** 跨渲染器原地替换会改写共享网络，影响未选中的消费者，转换前必须保存场景。旧节点保留在场景，便于手动检查/回滚。

### 8.4 CC 失败分类

- **关键失败（阻止该材质并回滚 CC 边）：** 目标模式配置缺失/无可用模式 `mode_configuration_failed`；目标模式开关写入/回读/验证失败 `mode_switch_failed` / `mode_verify_failed`；节点创建失败 `node_create_failed`；CC 输入查询/读取/写入/验证/连接失败 `input_*`；输入遮罩不安全 `unsupported_mask`；缺少输出角色 `output_role_missing`；关键接线/边快照/重定向/旧输入断开/输出连接失败；派生参数组合恢复无法确认 `recovery_failed`。
- **非关键 WARN `issues`（保留接线及其他参数）：** 源模式缺失/受驱动/读失败/无匹配/歧义/不支持模式 `switch_missing` / `switch_driven` / `switch_read_failed` / `no_mode_match` / `ambiguous_mode` / `unsupported_mode`；源参数缺失、受驱动、读失败、形状非法、非有限、越界、`not_writable`、`unsupported_algorithm`、`approximate_rule`、目标算法不匹配、范围/`accepts` 拒绝（`out_of_scope` / `unsupported_combination`）、普通目标参数写入/回读/范围失败；源遮罩 `input_mask` 只用于关键失败不属此列表。
- **无目标 CC 配置时的自定义配置降级：** 官方自带渲染器均有 CC 配置；若用户自定义/扩展配置使目标渲染器完全没有 CC 配置，直连 CC 且有上游输入时绕过 CC 并记 `target_cc_missing` WARN（连接失败为关键 `bypass_connect_failed`）；直连 CC 但只有常量输入时为关键 `bypass_input_missing`；多级或串联链记 `unsupported` issue，源网络不动、目标材质通道未接线但材质仍计成功并进入 `with_issues`。配置目录缺失/校验失败则整目录拒绝，源 CC 不再被识别，按普通连接处理（不做 CC 专用改写）。

## 九、纹理、色彩空间与上游网络

### 9.1 转换中的纹理行为

- **保留现有节点：** 转换不改写或复制已有 `file` 节点结构，纹理连接经 `smart_connect` 迁移（先直连，再 `outColor`，再 `outAlpha` 回退解决类型不兼容）；源网络上的纹理路径、`colorSpace`、`file` 节点和共享上游默认保持不变（唯一例外是成功后按 4.6 开启 `alphaIsLuminance`，或金属度联合路径/目标渲染器策略跳过它）。KitBash3D 报告核对 5,550 条贴图输入，路径、色彩空间与 Alpha Is Luminance 均未变化；往返后透明度通道恢复原输出插口。
- **无渲染器原生纹理节点抽象：** 转换器和 Builder 都使用 Maya `file` + `place2dTexture` 链；不创建 `PxrTexture` 等渲染器纹理节点，也不转换上游这类节点。`native_patterns` 命中时只告警/置换跳过，不求值、不改写。纹理格式不限于 PNG；转换不读取图像像素，也不校验文件是否可读。PxrSurface 金属度近似是唯一会解码图片内容的路径（见 5.3）。
- **Builder 的 `file` 细节：** 为每个通道创建 `file` 与一个 `place2dTexture`，执行 `config` 中的 p2d 连接；`fileTextureName` 直接写入传入路径；标量/alpha 通道按 7.1 设置 `alphaIsLuminance`。不读取图片元数据；Batch Builder 的分辨率/位深来自文件名标记。
- **置换上游：** 已有置换节点的纹理输入直接连接/经 Builder 链，不复制上游网络；RenderMan 向量输入只告警不传递。

### 9.2 色彩空间自动匹配

`config/colorSpace.json` 定义角色别名与通用属性角色映射：

| 角色 | 可识别的 OCIO/色彩空间名称（`colorSpaces.{role}.aliases`） | 通用属性角色（`commonAttributeRoles`） |
|---|---|---|
| `srgb` | `Utility - sRGB - Texture`、`sRGB - Texture`、`sRGB`、`sRGB Encoded Rec.709 (sRGB)` | `baseColor`、`specularColor`、`transmissionColor`、`subsurfaceColor`、`coatColor`、`fuzzColor`、`emissionColor` |
| `raw` | `Utility - Raw`、`Raw`、`Non-Color`、`Data` | `metallic`、`roughness`、`specularRoughness`、`normal_bump`、`displacementTexture`、`opacity` |

兼容规则：

- 匹配由 Name Driver（`texture_channels.json` 通道 `type` 映射 role，命中 `color`→`srgb`、其余→`raw`）和 Channel Driver（沿 `file` 下游追踪，匹配 `commonAttributeRoles` 加上 `config/material/*.json` 扩展的属性关键词）驱动；ColorSpace 是独立标签页，不在材质转换中自动修改 `file.colorSpace`。
- 状态为 `MATCHED`、`CONFLICT`、`AMBIGUOUS`、`UNMATCHED`、`INVALID`。只有 `MATCHED` 会应用到 `file.colorSpace`；`Apply Selected` / `Apply All Matched` 写入前重新匹配，过期建议计入 `stale` 不写；其余状态不会自动应用。
- 整套共有关键词（同一目录 ≥60% 文件且目录 ≥3 个 `file` 节点）不作为单文件证据；追踪深度/节点预算截断使 channel 证据不完整时，仅靠 channel 证据的匹配降级为 `AMBIGUOUS`（需人工确认）；文件名证据完整仍可 `MATCHED`。
- 手动 Colorspace Assignment 从 Maya 实际可用 input spaces 选择并只应用选中行，不改匹配器配置；工具可对全部 file 节点设置 `ignoreColorSpaceFileRules`。
- 自定义通道名（Custom Channel Names）经共享 `ConfigLoader` 同时作用于 Colorspace；应用前重新匹配，通道别名/手动 Ignore/OCIO 可用性变化会计入 stale。
- RenderMan 金属度统计读取 `file.colorSpace` 时另有更窄识别列表（见 5.3）；未识别或受驱动/调整非中性则拒绝统计并走 WARN 回退，不修改 `file.colorSpace`。

### 9.3 上游网络与外来模式

- 属性传递前，跨渲染器转换会检查每个已连接属性的上游历史（含节点自身），匹配非目标渲染器的 `native_patterns`（当前为 RenderMan 的 8 个类型）时记 WARN `Native pattern <node> (<type>) may not evaluate in <target>`；历史查询失败记 `Unverified upstream pattern`；不会断开或改写这些节点。
- RenderMan 置换上游命中 `native_patterns` 时跳过该 SG 的置换转换并告警（见 6.2）。
- CC 链作为上游单独处理（第八章），不把 CC 节点当作普通纹理节点拷贝；中间节点保留原位。

## 十、往返损失与近似汇总

### 10.1 KitBash3D Storefronts 往返实测

以下往返统计来自 44 个 Arnold Standard Surface 材质组成的场景（另 5 种源材质由它们内存转换生成），每个方向均 44 例；该验证早于 RenderMan 配置，不包含 `PxrSurface`。表中数值只衡量往返还原程度：

| 源材质 | 经 V-Ray 往返恢复全部核对项 | 经其余目标往返（每个方向） | 主要原因 |
|---|---:|---:|---|
| `aiOpenPBRSurface` | 0/44 | 44/44 | 经 V-Ray 往返时自发光折叠颜色和无权重 + SSS 半径/缩放缺失 |
| `aiStandardSurface` | 3/44 | 44/44 | 经 V-Ray 往返的关闭自发光颜色变化 + SSS 差异 |
| `RedshiftMaterial` | 3/44 | 44/44 | 同上 |
| `RedshiftOpenPBRMaterial` | 0/44 | 44/44 | 自发光折叠 + SSS 半径/缩放到目标默认 |
| `RedshiftStandardMaterial` | 3/44 | 44/44 | 关闭自发光颜色变化 + SSS 差异 |
| `VRayMtl` | 同类型跳过 | 44/44 | — |

1,320 次转换中 1,109 例往返核对项全部一致，其余 211 例差异只涉及已关闭通道：205 例自发光颜色差异（权重为 0 时源白色转回为黑色；AtlasBanners、AtlasBannersB、LightsTA 保留发光贴图）与 88 例 SSS 差异有 82 例重叠。全部 1,320 例的有效发光效果一致；SSS 权重均为 0，缩放从 `(1,1,1)` 恢复为目标默认 `(1,0.5,0.25)`。透明度方面，AtlasBanners、AtlasBannersB、LeafAtlas 在 Arnold OpenPBR 与 V-Ray 间共享同一贴图的 `outAlpha` 或 `outColor`，往返后恢复原插口。上述 KB3D 数值是 `emission_scale` 倍率换算与无辅助节点整改之前的历史实测，未在本次规则下重跑；新规则的非渲染验证见[材质验证](../verification/MATERIALS_zh.md#emission-conversion)。

### 10.2 损失与近似机制

| 功能/通道 | 损失、近似或行为 | 后果/边界 |
|---|---|---|
| 自发光（V-Ray 折叠） | 转入 V-Ray 时按颜色×有效权重合成，不创建 `multiplyDivide`；静态常量与有效权重为 1 的连接颜色精确，静态权重 0 置黑；动态权重或需缩放的其他连接保留可用颜色并逐材质 WARN。转出时仅能按静态纯黑/非黑或连接恢复权重 0 / 目标除数 `f`。 | 往返不能恢复独立颜色/权重、关闭的贴图或原始权重；满足精确条件的有效发光保持，其余情况保留颜色并记录损失告警（KB3D 旧数据见 10.1）。 |
| 自发光除数（OpenPBR / 场景设置） | `aiOpenPBRSurface` 读取 `defaultArnoldRenderOptions.nitsPerUnit`（默认 1000），`RedshiftOpenPBRMaterial` 按 `enableUnits` 取 683/1000（默认 683）；动态权重无法乘倍率时保留连接并告警。设置节点读取失败/属性缺失/非法值时跳过发光写入并告警，不初始化节点或改全局单位。 | 不改变场景单位、灯光或偏好；默认值只用于节点缺失；动态连接倍率丢失；`nitsPerUnit`/`enableUnits` 组合外的设置或自定义渲染器需配置声明；未验证像素级外观保证。 |
| 次表面散射（V-Ray） | 不映射 `subsurfaceRadius` / `subsurfaceScale`；转出到其他目标时使用目标默认值，转向 V-Ray 时目标不写这些属性；即使 SSS 关闭也报告限制，启用/有连接时 WARN。 | 缩放/半径丢失（KB3D 中 SSS 权重为 0 仍产生差异）；不创建 FastSSS 材质。 |
| Roughness/Glossiness | V-Ray 的 `useRoughness=0` 时，反射、涂层和 Sheen 的 Glossiness 常量按 `1 - x` 换算，有连接时在目标插槽前各接一个 `reverse`。`useRoughness=1` 时直传，漫反射粗糙度不反转。 | 转回 V-Ray 时设置 `useRoughness=1`，保留已反转的连接。 |
| 各向异性符号与旋转 | Arnold / RedshiftOpenPBR 无符号 `[0,1]`，V-Ray / RedshiftMaterial 有符号 `[-1,1]`；负值转无符号只 WARN；`rotation` 不转换。 | 方向信息丢失；不阻止转换。 |
| PxrSurface 未映射通道 | 转入目标时 `specularWeight` / `specularColor` / `coatWeight` / `coatColor` / `coatIor` / `subsurfaceRadius` / `subsurfaceScale` / `fuzzRoughness` 无目标映射；转出 PxrSurface 时这些字段使用目标默认值。 | 非中性/有连接值记 WARN `no target mapping` 或 limitations，不阻止转换；不能逐值往返。 |
| PxrSurface 金属度近似 | 常量/贴图正向写入、反向推断、透明度路径、色域不转换、静态统计等见第五章。 | 近似参数、纹理统计静态、被拒绝的反向推断不写金属度；往返纹理通道可恢复但外观不保证，必须复核。 |
| V-Ray 线性/幂对比度与 Gamma | 高级增益 Gamma 组合与对比度共用 `adv_contrast`，不能同节点并存；V-Ray standard 饱和度 `midpoint_scale` 与其他内置源 `hsv_scale` 跨族拒绝；advanced 的 saturation/hue `writable:false`。 | 非中性不可表示参数只报告并丢失（WARN），保留其他参数和接线；无补偿节点。 |
| CC 模式与来源限制 | Redshift 目标只创建 `default`，`updated` 的 Gamma/饱和度可从源传出但不能写回；Redshift/Maya 仅检测参数不写；V-Ray `advanced_fstops` 仅源、`advanced_printer` 不支持；源模式未知不猜参数。 | 往返会丢失不可表示或仅检测参数；目标 CC 仍创建并按有效接线替换。 |
| CC 角色/遮罩/派生属性 | Redshift 与 RenderMan 无 Alpha 输出；RenderMan 输入遮罩必须恒 1；RenderMan 要求统一 RGB、HSV value=1、`outputMax=outputMin+1`；V-Ray `adv_base` 必须取 pivot。 | 缺少所需输出角色/遮罩不安全为关键失败且不改源网络；不满足统一性/派生一致性为 WARN 并跳过该参数。 |
| CC 输出角色缺失与共享 | 跨渲染器原地替换会改写所有下游消费者（含未选中的共享材质）；旧 CC/中间节点保留。 | 未选中材质网络受影响；必须保存场景；回滚仅恢复本材质边。 |
| 凹凸/法线空间与旧节点 | 物体空间法线转到 Arnold / RenderMan 降级为默认切线并 WARN；Redshift 旧 `RedshiftNormalMap` 物化只保留路径，不搬 repeat/wrap/uvSet/flipY/unbiasedNormalMap/色彩空间。 | 空间/UV 变换语义丢失只能人工复核；物化失败让整个材质转换失败。 |
| 置换 | RenderMan 仅传递标量 `dispScalar`，向量输入 `dispVector`/`modelDispVector` 有值/连接时告警省略；原生 `displacementShader` 与原生互转在槽位冲突时告警不新建；外来模式置换跳过。 | 向量置换/槽位差异/外来上游网络不在往返中保留；无纹理置换跳过不建空节点。 |
| 纹理上游网络 | 不转换 `PxrTexture` 等原生纹理节点；CC/中间节点复制规则见第八章；`smart_connect` 可能改选输出插口。 | 跨渲染器原生模式仅 WARN/跳过；目标渲染器可能无法求值；需人工重建节点网络。 |
| Alpha Is Luminance | 仅成功提交后按目标策略修改源 `file.alphaIsLuminance`；Redshift/RenderMan 目标跳过；PxrSurface 源跨渲染器导出跳过。 | 共享文件被修改可能影响其他材质；跳过时目标不会自动获得该属性修正；失败记 WARN。 |

## 十一、失败处理、事务与配置边界

### 11.1 结果与状态

- `ConversionResult` 字段：`created`、`converted`、`wired`、`total_sgs`、`skipped`、`reason`、`sg_failures`、`restored`、`wired_before_rollback`、`rollback_failures`；`summarize_results()` 汇总。
- `BuildResult` 字段：`material`、`new_material`、`built`、`reason`、`issues`、`failures`；`summarize_build_results()` 汇总。
- 各转换器共用 `TransferOutcome`（`ok`、`issues`、`critical`、`unsupported`），`bool(outcome) == ok`。
- **`unwired`：** 材质创建成功但全部 SG 接线失败（`total_sgs > 0 and wired == 0 and bool(sg_failures)`）计入失败，不会被静默当作成功；无 SG 的浮动材质不计入失败。按“任一失败即回滚”，`wired` 只可能为 `0` 或 `total_sgs`，`partially_wired` 是保留模型能力、当前不可达；回滚前成功接线数保存在 `wired_before_rollback`。
- **跳过：** 已是目标类型或按规则跳过的材质计入 `skipped`，不计入失败。SG 枚举失败在创建目标材质**之前**中止并设 `reason`、计入失败。
- **非关键：** 普通通道问题、未映射源值、金属度近似及被拒绝推断、CC 参数级问题、外来节点模式等写入 `issues`，`converted` 仍为 `True`，汇总计入 `with_issues` 并输出 WARN；不会静默吞掉，也不把手动检查变成失败。

### 11.2 SG 接线事务

1. 提交前 `_snapshot_sg_wiring()` 记录每个 SG 的源/目标 surface 与 displacement 专用槽及标准槽当前上游连接，返回快照与不可读列表。
2. 快照不完整（任一槽读取失败）时在改接前中止：`reason = "failed to snapshot shading engine wiring"`，不可读槽记入 `sg_failures`，`wired=0`、`converted=False`（材质已创建但计入 `unwired`），场景零改动，新材质保留但未接线。
3. 目标插槽若已连接无关节点，在任何改接前以 `refusing to overwrite unrelated shading engine connection` 拒绝：`sg_failures` 记录冲突，`wired=0`、`converted=False`，接线不变。
4. 快照完整时按 SG 提交 surface 和 displacement；只断开属于被转换源材质/源置换且位于不同插槽的旧链接。任一提交失败则只回滚本次实际改写过的 `(sg, slot)` 对；未改动的插槽不误恢复；`restored`、`sg_failures`、`wired_before_rollback` 记录恢复情况，`converted=False`。锁定插槽无法恢复记 ERROR。
5. CC 边与 SG 提交处于同一材质事务链：SG 失败同样回滚该材质已改写的 CC 边；整批共享一个 Undo chunk，一次 Ctrl+Z 撤销整批已成功和失败的变更；之前已成功材质保留。旧节点、旧 SG 成员关系不变（KB3D 核对 1,320 例目标类型和表面接线、5,578 条 SG 成员记录及原置换接线保持）。

### 11.3 配置边界

- **配置校验层级：** JSON 结构、字段/类型/未知字段、注册表与跨引用先离线校验；Maya 实体校验用临时节点核对 `node_type` 与属性（含前置条件、反转、置换、金属度模型属性、CC 输入遮罩与输出角色），并通过节点类型上的 `attributeQuery(attribute, type=node_type, ...)` 校验 `emission_scale` 设置属性存在且类型为数值/布尔。失败整目录拒绝。重复 `node_type` 保留首个并记 ERROR；注册表重复 JSON 键一律报错并拒绝整个注册表。
- **扩展边界：** 在现有通用能力内新增材质 = 在 `config/material/` 添加 JSON（须有注册且非 `native` 渲染器、`node_type`、`uiPanel_display_name`、`renderer`、属性映射等；渲染器专属自发光除数通过 `material.emission_scale` 声明）；新增渲染器 = 在 `config/renderers.json` 注册并添加材质及可选 bumpNormal/CC JSON；新增 Builder 通道策略、CC 编解码/算法、渲染器自带纹理节点仍需扩展 Python 与测试。已注册但未使用的条目不报错，`native` 分组可无材质但不能作为 `material.renderer`，非原生 CC/bumpNormal 段须有对应材质配置。JSON `material` 字段或 CC 字段的错误校验会在配置指南/参考中说明；本指南只列用户兼容性结论。
- **CLI/GUI 操作状态：** 批量处理期间 UI `OperationGuard` 拒绝跨标签页重复提交并禁用提交控件；场景命令仍留在 Maya 主线程，不引入后台线程或并行场景操作。`processEvents()` 期间不会启动第二批次；这与转换/构建结果兼容语义无关，但影响批量操作预期。
- **日志：** 所有失败/警告写入统一结构化 Logger（环形缓冲上限与 UI 模型一致），Log 标签页可筛选；带节点日志可右键选择节点（`nodes` 为一次性快照；不解析消息文本）。配置校验的插件缺失整组 SKIP 不算 ERROR/WARN。

## 十二、验证数据、覆盖与未验证范围

### 12.1 材质转换与往返验证

- **KitBash3D Storefronts（2026-12-16，Maya 2024，MtoA 5.5.6.2，Redshift 2026，V-Ray 7）：** 原场景 447 个网格、44 个 Arnold Standard Surface 材质、44 个着色组、185 个文件节点。30 个跨材质方向共 1,320 次转换全部成功；6 组同类型转换共 264 例全部按预期跳过；1,109 例往返核对项全部恢复，211 例差异仅为关闭通道的自发光颜色和 SSS 半径/缩放（见第十章）。核对 27,450 项共有静态参数和 5,550 条贴图输入，路径、色彩空间和 Alpha Is Luminance 未变；44 组法线链路的来源、接线、切线空间模式和强度符合预期；62 个批次均可一次撤销；额外 176 例 Arnold Standard/OpenPBR ↔ V-Ray 直接转换与主批次一致。
- **覆盖边界：** 该报告的 5 种非 Arnold 源材质由 44 个材质在内存中转换生成，因此反向测试不能覆盖原生 Redshift 或 V-Ray 工程的所有写法；该报告不包含 RenderMan，也不验证原生 Redshift/V-Ray 外观差异。详细报告见 [Material verification](../verification/MATERIALS.md)（[简体中文](../verification/MATERIALS_zh.md)）。
- 自发光及 Glossiness 往返测试分别核对零新增补偿节点和反转节点不累积，详见[材质验证](../verification/MATERIALS_zh.md#emission-conversion)。
- **RenderMan PxrSurface 正式转换器验收：** 七套参考贴图各含四个主体，连续两轮 Arnold → PxrSurface → Arnold，共 112 次转换。文件路径、色彩空间和 `alphaIsLuminance` 保持，金属度恢复为原文件 `outColorR`；新增节点仅有目标材质和法线节点。首次正向结果进行 XPUCPU 实渲（480×270、粗糙度 0.3、最大采样 128、串行、每次日志确认 20 个线程）：相对已有 Arnold 参考，在 48,524 个主体像素上仅分析时对 RenderMan 乘标定增益 1.021517，Metal022、023、026、024、021、032、029 的主体平均亮度偏差依次为 `+0.62%`、`+1.94%`、`+0.93%`、`−0.01%`、`+0.80%`、`−3.30%`、`−0.37%`；单物体最大平均亮度偏差 `+6.57%`（Metal023 圆柱），Metal023 红通道均值偏高 `20.77%`，Metal029 方块亮度 P99 偏高 `36.92%`。反向仅验证接线，未做反向渲染验收。
- **RenderMan 参考渲染的其他边界：** 七套 ambientCG 参考对比和 m=0.5 常数基色贴图对比均由正式转换器之外的脚本产生，不是正式转换器整批往返；不含工作流、反转、数学、色域转换或烘焙纹理辅助节点。表内均为样本内实测结果，0.8 分界与 3.15/4.5 指数不是通用物理标定；详见 [Material verification](../verification/MATERIALS.md)（[简体中文](../verification/MATERIALS_zh.md)）。

### 12.2 颜色校正验证

- **实景转换（最新 2026-12-19，基准提交 `343894c`）：** 环境 Maya 2024、Python 3.10.8、MtoA 5.5.6.2、Redshift 2027.1.0、V-Ray 7.40.02、lookdevKit 1.0、OCIO ACEScg。只读打开客户场景，只转换 203 个 `RedshiftMaterial`（排除 8 个 `RedshiftStandardMaterial`），Arnold 与 V-Ray 各自独立进程从原始场景转换；场景与引用文件哈希未变，未保存、未渲染。结果：Arnold `aiOpenPBRSurface` 203/203 材质与 SG 接线成功、49/49 CC 有效倍率回读正确、0 失败、1 个材质有 issues；V-Ray `VRayMtl` 203/203、49/49、0 失败、37 个有 issues（36 个预期 Saturation `unsupported_algorithm` + 1 个 Contrast `not_writable`）。历史 2026-12-17 轮次 issues 为 46/41，当前问题原因不同不可直接比较。转换阶段耗时约 2.24 s / 2.27 s（不含 Maya 启动、加载、诊断，不是性能承诺）。共识别 53 个源 CC，49 个参与转换，4 个仅服务被排除材质保持不变；`Gamma=1.5 / Level=1.25` 组合在 Arnold 与 V-Ray 两端实际回读正确，V-Ray Gamma 派生参数组符合预期。
- **实景验证的其他结果：** CC 原地替换保留旧 CC、目标 CC 接管上游输入并重定向下游、中间 `layeredTexture` 原位保留不复制、每个参与材质的 `outColorR` 分量路径 1 条正确转换、不增加补偿/辅助节点；共享 CC、串联 CC、常量输入在合成真实 Maya 场景验证。跨阶段失败传递 6 个主用例和 8 个补充用例覆盖中性/不可写/受驱动/读取失败/缺失的属性阻止依赖 Gamma 写入，且保留有效 Gain 与接线；`read_failed` 与 `missing_attribute` 使用局部故障注入。客户场景没有置换连接，不能据此宣称完成实景置换验证；预览渲染曾用于检查输出管线，Arnold 预览洋红轮廓、V-Ray 接近全黑，不能用于外观、灯光或像素验收。
- **三端色卡（24 个 ACEScg ColorChecker 2014 色块对 Redshift 2027.1.0 `updated`）：** 验收标准为线性 RGB 逐通道最大绝对误差 ≤ `0.05`（含，按未舍入值判定）。直通两端最大差异均 `< 0.00005`；Redshift 默认 CC 相对直通约 `0.00293` 未扣除。

| Redshift `updated` 输入 | Arnold 候选与最大误差 | V-Ray 候选与最大误差 |
|---|---|---|
| Saturation 0.7, Level 2 | Saturation 0.7、Multiply 2：**0.00580 通过** | Advanced Gain 2、Saturation −0.3：**0.18616 超差** |
| Contrast 0.1 | Contrast 0.2、中心 0.5：**0.21662 超差** | Standard Contrast 0.2：**0.21662 超差** |
| Gamma 1.5, Level 1.25 | Gamma 1.5、Multiply 1.25：**0.00316 通过** | Advanced Contrast 1.5、Base 1、Gain 1.25^1.5：**0.00316 通过** |

- **合成板（30 个额外输入：23 个常规 0–1、5 个 HDR、2 个含负分量；对比度行用拟合直线中心 0.5、斜率约 0.784）：** Arnold 饱和度最大误差分别为 `0.00053` / `0.00075` / `0.56016`；V-Ray 饱和度 `0.30016` / `1.05000` / `0.64016`；Arnold / V-Ray 线性对比度 `0.16896` / `2.81790` / `0.47716`（Arnold）与 `0.16896` / `2.81790` / `0.32047`（V-Ray）；Arnold Gamma `0.00043` / `0.00076` / `0.67751`；V-Ray Gamma `0.00043` / `0.00076` / `0.42751`。范围依据：Arnold 饱和度 1.5 在常规色块最大误差达 0.30，因此只启用 `S∈[0,1]` 的降饱和度；V-Ray 饱和度和两端对比度继续提示；含负分量输入不在映射保证范围内，未知贴图像素按非负假设、不扫描图像。对比度分段曲线是未验证的后续方案，当前不插辅助节点。
- **RenderMan `PxrColorCorrect` 交叉证据（Maya 2027 / RenderMan 28.0）：** 24 块合成 ACEScg 色卡，与 Arnold、Redshift updated、V-Ray 分别做双向比较；每条取 72 个未舍入线性 RGB 通道均值最大绝对误差，不裁剪、不扣除旁路误差；按 ≤0.05 判定 42 条中 34 条通过，通过项最大误差 `0.000737`。方向摘要：RenderMan ↔ Arnold 通过 gain、offset、gamma、saturation、hue、exposure，拒绝 contrast 与 pivot 各 `0.500000`；RenderMan ↔ Redshift updated 通过 gain、gamma、saturation、hue，拒绝 contrast `0.684328`；RenderMan ↔ V-Ray 通过 gain、offset、gamma、contrast、pivot、hue、exposure，拒绝 saturation `0.098738`。需要转换为标量时实验使用各分量相等的统一 RGB 控件；V-Ray 双向对比度换算要求输入和中心为正。该证据不能证明任意参数组合、带符号输入、遮罩或独立 Alpha 等价；正式转换器守卫由 JSON 声明，可能比参考表更窄。完整条件、方法、表格与限制见 [Color-correction verification](../verification/COLOR_CORRECTION.md)（[简体中文](../verification/COLOR_CORRECTION_zh.md)）。

### 12.3 已覆盖与未验证概览

| 领域 | 已有验证覆盖 | 未验证 / 不能外推 |
|---|---|---|
| 六种非 RenderMan 材质互转 | KB3D 30 方向 1,320 例、往返、贴图/法线核对、撤销；Arnold Standard/OpenPBR ↔ V-Ray 额外 176 例 | 其他 5 种源的测试材质由 Arnold 内存转换生成，不代表原生 Redshift/V-Ray 工程所有写法；不覆盖 RenderMan |
| `PxrSurface` 材质转换 | Arnold ↔ PxrSurface 七套贴图×四主体两轮共 112 次；文件路径/色彩空间/alpha 保持；正向 XPUCPU 实渲均值与偏差数据 | 其他材质方向（PxrSurface ↔ Redshift/V-Ray）配置存在但未整批实景/实渲；反向只验接线未渲染；PxrSurface 未做完整 UI 实景长期验证 |
| PxrSurface 金属度 | 常量/单通道 PNG 统计模型单元测试；参考渲染数值与往返文件通道 28/28 恢复；Builder/Batch 测试 | 0.8 分界和指数为有限样本拟合；未外推低金属度、UDIM、动画、任意通道、独立 Alpha、带符号输入、其他照明；部分参考渲染由转换器外脚本产生；静态统计需重新转换 |
| CC 实景 | RedshiftMaterial → Arnold OpenPBR、V-Ray：203/203、49/49 CC，问题分类、CC 替换与失败传递 | 未执行实景渲染；不覆盖其他源材质/目标组合的全部实景；客户无置换连接；预览不可用于外观验收 |
| CC 色卡 | Redshift updated 对 Arnold/V-Ray 24 色块、30 合成板；RenderMan PxrColorCorrect 对 Arnold/Redshift updated/V-Ray 42 链接 | 仅已测映射/组合；≠任意参数组合、负值、独立 Alpha、遮罩；未知贴图像素假设非负；`Advanced Fstops` 只作源解码、Printer Lights 不支持 |
| Bump / 置换 / Builder | 单元测试与 mayapy 集成测试覆盖节点映射、专用槽位、事务、Builder 通道、移除资源等；RenderMan live 测试覆盖 PxrSurface Builder/CC/bump/置换/槽位/alpha 策略（不渲染） | 自动化测试不执行外观渲染；未覆盖所有材质×通道的渲染像素等价；RenderMan Builder 无实景材质验收 |

## 十三、相关文档

- 项目首页：[English](../../README.md) · [简体中文](../README_zh.md)
- 用户指南：[English](USER_GUIDE.md) · [简体中文](USER_GUIDE_zh.md)
- 材质转换参考：[English](../reference/CONVERSION.md) · [简体中文](../reference/CONVERSION_zh.md)
- 颜色校正参考：[English](../reference/COLOR_CORRECTION.md) · [简体中文](../reference/COLOR_CORRECTION_zh.md)
- 材质验证报告：[English](../verification/MATERIALS.md) · [简体中文](../verification/MATERIALS_zh.md)
- 颜色校正验证报告：[English](../verification/COLOR_CORRECTION.md) · [简体中文](../verification/COLOR_CORRECTION_zh.md)
