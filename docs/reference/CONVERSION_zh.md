# 材质转换规格

**简体中文** | [English](CONVERSION.md)

[项目首页](../README_zh.md)

本文规定 Material Converter 如何通过通用 PBR 属性格式，把源 Maya 材质网络转换为已配置的目标材质。所有渲染器走同一套机制；渲染器名称只作为配置表中的取值出现。属性名、节点类型、渲染器标识与渲染器级策略均来自 JSON 配置，而不是 Python 中的硬编码分支。

相关文档：

- 配置与校验：[配置参考](CONFIGURATION_zh.md) | [Configuration reference](CONFIGURATION.md)
- 颜色校正转换：[颜色校正转换](COLOR_CORRECTION_zh.md) | [Colour-correction conversion](COLOR_CORRECTION.md)
- 兼容性与已知限制：[兼容性与已知限制](../guide/COMPATIBILITY_zh.md) | [Compatibility](../guide/COMPATIBILITY.md)
- 实验条件、结果与适用范围：[材质验证](../verification/MATERIALS_zh.md) | [Material verification](../verification/MATERIALS.md)

---

<a id="conversion-flow"></a>

## 转换流程

```text
源材质属性与连接
    -> [源材质配置] -> 通用属性
    -> [目标材质配置] -> 目标材质属性与连接
```

`config/material/common.json` 定义通用属性，`config/material/<NodeType>.json` 把它们映射到 Maya 原生属性。`config/renderers.json` 提供渲染器级策略，`config/bumpNormal.json` 与 `config/colorCorrection/` 提供专用映射。

### 当前配置的材质类型

下文表格统一使用以下短列名：

- **aiOpenPBR** = `aiOpenPBRSurface`
- **aiStd** = `aiStandardSurface`
- **RS Material** = `RedshiftMaterial`
- **RS OpenPBR** = `RedshiftOpenPBRMaterial`
- **RS StdMat** = `RedshiftStandardMaterial`
- **VRayMtl** = `VRayMtl`
- **PxrSurface** = `PxrSurface`

| 材质配置 | 渲染器 ID | 插件 | 显示名 | 材质后缀 |
|---|---|---|---|---|
| `aiOpenPBRSurface` | `arnold` | `mtoa` | Arnold OpenPBR Surface | `aiPBR` |
| `aiStandardSurface` | `arnold` | `mtoa` | Arnold Standard Surface | `aiStd` |
| `RedshiftMaterial` | `redshift` | `redshift4maya` | Redshift Material | `rsStd` |
| `RedshiftOpenPBRMaterial` | `redshift` | `redshift4maya` | Redshift OpenPBR | `rsPBR` |
| `RedshiftStandardMaterial` | `redshift` | `redshift4maya` | Redshift Standard Material | `rsStdMat` |
| `VRayMtl` | `vray` | `vrayformaya` | V-Ray | `vray` |
| `PxrSurface` | `renderman` | `RenderMan_for_Maya` | RenderMan PxrSurface | `pxrSurf` |

`material.short_name` 后缀仅用于转换后的**材质**节点命名 `{源材质}_{short_name}`（为空时回退为 `converted`）；Maya 可能在重名时自动追加编号。其他节点命名见各自机制章节。

### 通用属性分组

| `common.json` 分段 | 通用属性 |
|---|---|
| `base` | `baseColor`、`baseColorWeight`、`metallic`、`roughness` |
| `specular` | `specularWeight`、`specularColor`、`specularRoughness`、`specularAnisotropy`、`ior` |
| `transmission` | `transmissionWeight`、`transmissionColor` |
| `geometry` | `normal_bump`、`opacity`、`thinWalled` |
| `subsurface` | `subsurfaceWeight`、`subsurfaceColor`、`subsurfaceRadius`、`subsurfaceScale` |
| `coat` | `coatWeight`、`coatColor`、`coatRoughness`、`coatIor` |
| `fuzz` | `fuzzWeight`、`fuzzColor`、`fuzzRoughness` |
| `emission` | `emissionWeight`、`emissionColor` |
| `displacement` | `displacementScale`、`displacementTexture` |

`normal_bump`、`displacementScale` 与 `displacementTexture` 由凹凸/法线和置换转换器处理，主属性传递循环会跳过它们。颜色校正不是材质通用属性，而是由颜色校正转换器发现并替换的上游工具节点链。任一端声明 `material.metallic_model` 时，`metallic`、`baseColor` 与 `baseColorWeight` 也会从普通属性传递中移除，交由联合路径处理。

### 单材质流水线

1. 识别源节点类型并加载源、目标材质配置。配置缺失或未知时该材质失败。
2. 对每个已映射的通用属性收集源值与第一条入向连接，并额外收集已映射的 `normal_bump` 属性。采集对源网络只读；查询/读取失败记 WARN，并在传递阶段体现为 issue。
3. 解析两个配置之间声明的 `material.limitations`：启用中的限制记为材质 issue，未启用的限制只记信息。
4. 从源材质配置的输出属性（`material.output`，缺省 `outColor`）出发，以 `listConnections(..., type="shadingEngine")` 枚举着色引擎，保留首次出现顺序并去重。枚举失败会在创建目标材质**之前**中止，`reason` 为 `failed to enumerate shading engines`。
5. 以 `cmds.shadingNode(..., asShader=True)` 创建目标材质，置 `created = true`；后续步骤失败时新材质仍留在场景中。
6. 应用目标材质级前置条件。失败为 critical，并以 `failed to apply prerequisites` 中止。
7. 按渲染器是否相同分支。批处理会在进入本流水线前跳过源节点类型已等于目标类型的材质；下文“同渲染器”分支对应同一渲染器下的不同材质类型。
   - **同渲染器：** 在新材质上复用已有的凹凸/法线节点；上游链（包括颜色校正）不改写，直接连接到既有输出插槽；不转换置换。
   - **跨渲染器：** 收集上游颜色校正链，转换凹凸/法线节点，传递属性（其中跨渲染器 CC 链路会原地替换），并准备置换节点与计划，但不触碰任何着色引擎。
8. 凹凸/法线转换、属性传递、前置条件或置换准备中的任一 critical 失败，都在任何着色引擎改接之前中止，`reason` 指明失败阶段。
9. 将表面和置换接线作为一次着色引擎事务提交（见[着色引擎接线](#shading-engine)）。
10. 仅当整材质转换和着色引擎提交都成功后，按策略与源守卫执行 Alpha Is Luminance 修正（见[纹理共享与 Alpha Is Luminance](#texture-sharing)）；其失败为非关键 issue。

失败前已创建的新节点会保留在场景中供检查。旧源材质、凹凸/法线节点、颜色校正节点和置换节点不会被转换删除。批处理中的单材质失败相互隔离，详见[事务、回滚与 Undo](#transactions-undo)。

### 流水线中的颜色校正链

颜色校正（Color Correction，下文简称 **CC**）链的检测方式是：从每个有连接的材质属性出发，查询 `listHistory(start, future=False, pdo=True)`，并递归跟随实际的入向插槽连接。由此可发现直连 CC、经过中间节点的 CC 以及串联 CC 链。同渲染器转换不替换 CC。跨渲染器转换会在接目标材质通道之前，逐个原地替换已配置的源 CC：

1. 在改写前先快照全部下游信号连接与旧输入；在创建或改写任何节点前，先解析所有必需的输出角色。
2. 为每个源 CC 创建一个目标 CC（共享源 CC 在批次内复用，不重复创建）。按 `when` 顺序写入并验证目标模式开关；按 `params` 顺序写入可表示通用参数、回读/范围核对并编码派生输出。目标 CC 输入若源有上游连接则转移该连接，否则写入源常量 RGB 并回读验证。
3. 将源 CC 的每条下游信号边按对应角色重定向到替换节点，覆盖源材质、共享该 CC 的未选中材质、中间节点、下游分支，以及精确分量/Alpha 输出。断开被替换节点的旧输入，把最终输出接到目标材质通道，并保留旧 CC 节点和所有中间节点。不插入 CC 补偿或辅助节点。
4. 配置声明 `input_mask` 时，该遮罩必须无连接、存在、可读且等于 `1.0`；否则在创建任何目标 CC 或改写源边之前以 `unsupported_mask` 关键失败。
5. 目标 CC 配置声明 `output_roles` 时，必须提供所有需要的角色（`red`、`green`、`blue`、`alpha` 或主 RGB 输出）。缺少角色会在创建目标 CC 与改写边之前以 `output_role_missing` 关键失败。未声明 `output_roles` 的配置保持旧有的同名输出属性行为。

目标渲染器没有 CC 配置时有三种结果：直连 CC 且带上游输入时，将原始输入直接旁路到目标材质属性并记 WARN `target_cc_missing`；直连 CC 但只有常量输入时以 `bypass_input_missing` 关键失败；存在中间节点的间接链或串联链保持不动、目标通道不接线，并记非关键 unsupported issue。旁路连接本身失败时为 critical `bypass_connect_failed`。若整个 CC 配置目录在加载阶段被拒绝，CC 节点不再被识别，有连接的上游插槽按普通连接传递。模式与参数细节、编码、输出角色及 CC 专用失败码见[颜色校正转换](COLOR_CORRECTION_zh.md)。**跨渲染器原地替换会改写原场景网络，并可能影响共享该 CC 的未选中材质；转换前必须先保存场景。**

### 配置加载边界

无效的 `renderers.json` 会拒绝整个注册表，并阻止发布依赖它的材质、凹凸法线与 CC 配置；有效的非渲染器配置仍会加载。`renderer` 未知或属于原生分组、`node_type` 重复（按文件名排序后保留首个）或转换规则校验失败的材质配置不会发布，并记 ERROR。目标渲染器缺少 CC 配置、凹凸法线配置缺失、材质配置缺失分别按各自章节的失败或降级规则处理。字段语法与校验见[配置参考](CONFIGURATION_zh.md)。

---

<a id="weights"></a>

## 权重、取值与通道规则

<a id="no-helper-rule"></a>

除目标材质和真正的替换节点（Normal/Bump、Displacement、CC 等）外，Converter 仅允许为有连接的 Glossiness 转 Roughness 新建 `reverse`。禁止为自发光、权重折叠或其他效果补偿新增节点或改写共享上游。常量直接计算，无法准确表达的动态输入保留可用连接并逐材质记录 WARN 和 `issues`。旧节点保留，Builder 原始建链不变。

### 颜色/权重配对与黑色自动归零

`config/material/common.json` 声明以下颜色/权重配对：

`baseColor/baseColorWeight`、`specularColor/specularWeight`、`transmissionColor/transmissionWeight`、`subsurfaceColor/subsurfaceWeight`、`coatColor/coatWeight`、`fuzzColor/fuzzWeight`、`emissionColor/emissionWeight`。

某配对在源和目标两侧都有映射时，若源颜色与权重均无连接、颜色值恰为 `(0, 0, 0)` 且权重值大于 `0`，采集到的权重会在普通属性传递之前改为 `0`。这是对内存中源值的调整，不写回源材质，并记 INFO。金属度联合路径在该处理之前读取输入，因此被 `metallic_model` 消费的黑色颜色不会按本规则自动归零。

### 独立颜色与权重、折叠颜色与自发光倍率

材质配置可用 `material.fold_weight` 声明某个通用颜色属性为折叠表示。结构校验要求该颜色有映射、配对的权重未映射，并且该配对在 `common.json` 中唯一存在。当前配置在 `VRayMtl` 上将 `emissionColor` 声明为折叠。转换器不创建用于权重折叠的 `multiplyDivide` 或任何辅助节点；只有一侧声明折叠时按下列规则处理，自发光通道额外应用 `material.emission_scale` 除数倍率 `f = D_target / D_source`（见[自发光](#emission)与[配置参考的 `emission_scale`](CONFIGURATION_zh.md#material-emission-scale)）：

| 源表示 | 目标表示 | 行为 |
|---|---|---|
| 独立颜色 + 权重 | 独立颜色 + 权重 | 颜色原样保留；静态权重写入 `W × f`（不钳制到 1）；动态权重保留连接，`f ≠ 1` 时记录 WARN issue 报告未应用的倍率 |
| 独立颜色 + 权重 | 折叠颜色 | 静态颜色与静态权重直接写入有限分量乘积 `C × W × f`；静态权重为 `0` 时置黑（即使颜色有连接）。颜色有连接且有效权重 `W × f = 1` 时精确传递颜色连接与 CC；其他情况保留可用颜色（静态颜色原样写入，或连接颜色/CC 向目标折叠插槽传递）并逐材质记录 WARN issue，说明未折叠的权重、未应用的倍率或丢失的动态驱动（静态颜色配动态权重时保留静态颜色并报告丢失驱动）。 |
| 折叠颜色 | 独立颜色 + 权重 | 颜色原样传递；源静态纯黑时目标权重为 `0`，其他常量或连接颜色目标权重为 `f`（非自发光配对等效 `f = 1`）。连接在当前帧为零仍保留驱动。 |
| 折叠颜色 | 折叠颜色 | 常量颜色写入 `C × f`；连接颜色保留连接，`f ≠ 1` 时记录 WARN issue 报告未应用倍率 |
| 两端表示相同且无折叠 | 同源 | 普通映射直接传递；自发光权重或折叠颜色仍按 `f` 应用一次 |

对非自发光颜色-权重对，倍率为 `1`：独立 → 折叠时静态常量直接相乘，静态权重 `0` 置黑，连接颜色且权重为 `1` 精确直通，其余情况保留可用颜色并报告未应用权重或动态驱动。折叠 → 独立时，缺少源颜色数据或静态纯黑派生权重 `0`，连接或非常量非黑派生权重 `1`。静态黑色归零规则先执行且不写回源材质；不得重复缩放已转换的材质。折叠往返无法还原原始独立颜色/权重因子或被静音的贴图，只保证记录的有效发光或降级告警。

### 取值与连接传递

- **采集：** 只记录第一条入向连接（`source=True, destination=False, plugs=True`）；有连接的插槽没有数值。插槽存在性查询或 `getAttr` 失败会记 WARN，并体现为传递 issue。
- **连接：** `smart_connect` 先检查是否已经连接，然后依次尝试直连 `connectAttr(src, dst, force=True)`、`{src_node}.outColor -> dst`、`{src_node}.outAlpha -> dst`。连接失败记 WARN 并成为非关键 issue。每次回退都会用源节点的命名输出替代原输出插槽。CC 既有下游边重定向使用直接 `connectAttr` 以保留精确输出角色；最终目标通道连接走普通连接路径。
- **标量：** 直接复制。非有限浮点值（`NaN`/`Inf`）会被拒绝并记 WARN issue，因为 Maya 会静默接受它们。目标 Maya 属性类型为 `float3`/`double3` 时写入 `(v, v, v)`。源反转在写入前把有限标量变为 `1 - x`。
- **颜色：** 长度至少为 3 的元组/列表经 `setAttr` 写入；若失败则回退为只写第一个通道。既非标量也不是至少三通道颜色的值会被拒绝并记 WARN issue。
- **目标插槽缺失或查询失败：** 记非关键 issue 并跳过该属性。已映射属性的前置条件只在该通用属性被处理时执行；前置条件失败为 critical，整个材质失败。

### 目标前置条件

`material.prerequisites` 在新目标材质创建后执行一次；`attr.prerequisites` 在对应通用属性被处理时执行。前置条件与反转方面，转换只读取 `material.prerequisites`、`attr.prerequisites` 与 `material.invert`；`material.builder_prerequisites` 仅保留给 Material Builder。

| 材质配置 | 作用域 | 属性 | 值 |
|---|---|---|---|
| `RedshiftMaterial` | material | `refl_brdf` | `1` |
| `RedshiftMaterial` | material | `coat_brdf` | `1` |
| `RedshiftMaterial` | `metallic` | `refl_fresnel_mode` | `2` |
| `VRayMtl` | material | `useRoughness` | `1` |
| `VRayMtl` | material | `reflectionColor` | `[1, 1, 1]` |
| `VRayMtl` | `subsurfaceWeight` | `translucencyMode` | `6`（新版 SSS） |

`sssOn` 是 V-Ray 的 Legacy SSS 开关，不是通用 SSS 总开关；转换不设置它。当前 `VRayMtl` 的 `material.builder_prerequisites`（`subsurfaceColor -> translucencyMode=6`）不被转换路径消费。

### 已声明限制

每条 `material.limitations` 声明一个通道组、该组内缺失的若干控件、必须已映射的 `active_when` 通用属性以及提示消息。只有一侧缺少至少一个所列映射、而另一侧存在该映射时才会生成提示。当源 `active_when` 控件有连接、值非零或不可读，或任一丢失控件有连接时，该限制处于启用状态。启用提示记 WARN 并追加到 `result.issues`；未启用提示记 INFO，每批只记一次。仅当控件在另一侧有映射、在受限侧缺失时，才记入缺失控件。

| 材质配置 | 通道 | 缺失控件 | `active_when` | 消息 |
|---|---|---|---|---|
| `VRayMtl` | `subsurface` | `subsurfaceRadius`、`subsurfaceScale` | `subsurfaceWeight` | `Limited SSS support. Review scattering settings.` |
| `PxrSurface` | `subsurface` | `subsurfaceRadius`、`subsurfaceScale` | `subsurfaceWeight` | `Review mean free path and scene units.` |
| `PxrSurface` | `fuzz` | `fuzzRoughness` | `fuzzWeight` | `Cone angle and roughness are not interchangeable.` |

已声明的目标限制还会使这些属性不再触发通用的“未映射源值”提示。

### 未映射源值

若某通用属性没有目标映射，且未在目标 `limitations` 中声明，非中性源值会记 WARN issue `{attribute}: no target mapping; source value omitted`。非中性指有连接、非零有限标量，或任一通道非零的颜色。中性值只记 DEBUG 并跳过，不产生 issue。金属度联合路径还会额外把无连接的 `specularWeight`/`specularColor` 值 `1` 或 `(1, 1, 1)` 视为中性；当源 `coatWeight` 是无连接的常量 `0` 时，把 `coatColor`/`coatIor` 视为中性。

---

<a id="metallic"></a>

## 金属度

### 直接金属度映射与配置模型

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `metallic` | `baseMetalness` | `metalness` | `refl_metalness` | `base_metalness` | `metalness` | `metalness` | `—`（由 `metallic_model` 替代） |

有直接映射的材质按普通标量传递 `metallic`；`RedshiftMaterial` 在处理 metallic 时还会应用其 `refl_fresnel_mode = 2` 属性级前置条件。

材质配置也可以不直接映射 `metallic`，而声明 `material.metallic_model`。结构校验要求直接映射 `baseColor` 和 `baseColorWeight`、禁止直接映射 `metallic`，并要求六个互不相同的原生插槽名（`mode_attr`、`model_attr`、`energy_attr`、`face`、`edge`、`exponent`）及有限数值（`mode_value`、`model_value`、`energy_value`、`f0`、`split`、`dielectric_power`、`metal_power`、`mixed_power`）：`mode_value`/`model_value` 为整数，`f0`/`split` 在 `[0, 1]` 内，各 `*_power` 为正且 dielectric 与 metal 指数不相等。当前配置的模型为：

| 字段 | 当前值 |
|---|---|
| `mode_attr` / `mode_value` | `specularFresnelMode` / `0` |
| `model_attr` / `model_value` | `specularModelType` / `1` |
| `energy_attr` / `energy_value` | `specularEnergyCompensation` / `1` |
| `face` / `edge` / `exponent` | `specularFaceColor` / `specularEdgeColor` / `specularFresnelShape` |
| `f0` | `0.04` |
| `dielectric_power` / `metal_power` | `4.2` / `3.15` |
| `mixed_power` | `4.5` |
| `split` | `0.8` |

这是配置表，而不是按渲染器拆分的专用算法：任何声明 `metallic_model` 的材质配置都使用同一套代码。

### 金属度联合路径

只要**源或目标**任一侧的配置声明非空 `metallic_model`，转换就把 `metallic`、`baseColor` 与 `baseColorWeight` 作为一个联合路径处理：

- 源配置声明模型时，先由反向推断提取金属度族覆盖值（见下文）。若目标也声明模型，提取后的输入再用于目标正向近似。
- 目标配置声明模型时，`apply_metallic` 只写目标材质属性、只连接场景已有插槽；不创建辅助、算术、预转换、混合或补偿节点，也不修改源 `file` 节点或共享上游属性。
- 源 `baseColor` 若有 CC 链，会先转换该链，并用替换后的输出同时驱动漫反射颜色和反射正面。若 `metallic` 或 `baseColorWeight` 上游有 CC 链，该通道会从近似中移除并记 WARN `driven correction cannot be approximated safely`；随后普通传递循环在目标有映射时仍会处理该通道，未映射的非中性 metallic 会另行提示。
- 联合路径上，非中性或有连接的 `opacity`、`transmissionWeight`、`coatWeight` 都会产生显式 WARN issue，说明镂空 presence 与 RGB 不透明度、玻璃反射与折射控制、独立清漆权重并不等价。
- 金属度联合路径同样允许 Glossiness 反转，权重折叠仍禁止辅助节点。
- 从声明非空 `metallic_model` 的源配置跨渲染器转出时，跳过 Alpha Is Luminance 修正，避免修改被金属度统计读取的共享源贴图（见[纹理共享与 Alpha Is Luminance](#texture-sharing)）。

### 正向近似公式

令 `m` 为 `[0, 1]` 内的金属度，`C` 为基色 RGB，`B` 为基色权重，`f0 = model.f0`。常量或模型近似会先在目标材质上写入配置的 mode/model/energy 值，以及常量白色边缘色 `(1, 1, 1)`。目标映射属性写入：

```text
diffuseColor        = C                                  （连接或设置）
diffuseGain         = B × (1 − m)
specularFaceColor   = f0 × (1 − m) + C × m
specularFresnelShape = dielectric_power + (metal_power − dielectric_power) × m
```

在当前配置下指数为 `4.2 − 1.05 × m`。metallic 不是数值时跳过近似并记 WARN issue；有限常量超出 `[0, 1]` 时夹紧并记 WARN issue。每次常量近似都会追加一条 WARN issue，写明 `m`、`B` 和指数，并说明 Artistic Fresnel 参数映射是近似值、需要复核渲染。`m = 1` 且权重为常量时，还会额外提示目标中 `B` 不可观测。

`m` 为常量而输入有连接时：

- **连接 `baseColor`：** `diffuseColor` 保持该连接或常量。`m = 0`（`1e-4` 内）时，反射正面写常量 `(f0, f0, f0)`；`m = 1`（`1e-4` 内）时，同一个源 `baseColor` 插槽同时接到反射正面；中间 `m` 时读取连接 `baseColor` 的贴图统计线性化整图均值，把正面写成 `f0 × (1 − m) + mean(C) × m`，并记 WARN issue 说明局部反射纹理丢失、估计是静态结果。统计不可读时正面回退为常量 `f0` 并记 WARN issue。
- **连接 `baseColorWeight`：** `m = 0` 时权重连接直接接到 `diffuseGain`；`m = 1` 时增益为零，权重不可观测，断开连接、把目标增益置 `0` 并记 WARN issue；中间 `m` 时读取权重贴图线性标量均值，乘以 `(1 − m)` 后写成静态值，并记 WARN issue 说明空间变化丢失、估计静态；均值不可读时假设 `B = 1` 并记录。常量权重非法时也假设 `B = 1` 并告警。

### 单通道金属度贴图的统计规则

贴图统计为只读，只支持 `file` 节点的直接输出（`outColor`、`outColorR`、`outColorG`、`outColorB`、`outAlpha`）且限定在验证过的静态 PNG 子集中。其余输入一律拒绝，绝不把打包 RGB 遮罩或独立 Alpha 通道误当作反向金属度：

- **图像限制：** 静态绝对路径、非交错 PNG，1 位或 8 位灰度或 8 位 RGB；拒绝 `tRNS`、动画（`acTL`）或重复文件头。编码文件与解码扫描行载荷各限 64 MiB，像素数至多 `4096 × 4096`。可解码 1/8 位灰度与 8 位 RGB；接受的 RGB 子集不含 Alpha 通道，因此不使用 Alpha。
- **文件设置：** `invert=false`、`useFrameExtension=false`、`uvTilingMode=0`、`alphaGain=1`、`alphaOffset=0`、`colorGain=(1, 1, 1)`、`colorOffset=(0, 0, 0)`；这些属性必须为中性且不受驱动。`fileTextureName`、`colorSpace`、`alphaIsLuminance` 也不得受驱动。
- **色彩空间：** sRGB 变体（`srgb`、`utility - srgb - texture`、`srgb encoded rec.709 (srgb)`）按 sRGB 传递曲线逐值线性化（`x <= 0.04045` 时 `x / 12.92`，否则 `((x + 0.055) / 1.055)^2.4`）；`raw`、`utility - raw`、`acescg`、`scene-linear rec.709-srgb` 原值使用。不会做色域转换。
- **均值：** 按像素均匀平均（不按 UV 面积加权）；灰度均值复制到 RGB。`scalar` 在 `outColor`、`outColorR` 及灰度 `outAlpha` 时取 R，在 `outColorG` 时取 G，在 `outColorB` 时取 B；RGB 数据上的 `outAlpha` 会被拒绝。
- **反值候选：** 只有 Raw 色彩空间的单通道灰度 `outColorR` 才会返回 `inverse = {file}.outTransparencyR`；其他色彩空间或输出不提供反值候选。
- **缓存：** 统计以 `(路径, srgb)` 为键，通过上下文局部作用域只在一次 `convert_all` 或一次 Builder 批处理内缓存数值均值/通道数，不跨操作复用。

### 正向金属度贴图路径

`metallic` 有连接时，从该插槽读取统计。统计不可用或不含数值标量均值时，近似回退为保守的介电值 `m = 0`，不连接反值透明度，并记录 WARN issue。有限均值超出 `[0, 1]` 时夹紧并记 WARN issue。

**验证后的直接贴图路径。** 仅当 metallic 插槽的统计提供了 `inverse` 插槽，且 `baseColorWeight` 为常量 `1`（`1e-4` 内）时使用。此时：

- `diffuseColor` 与 `specularFaceColor` 都接收基色（连接到同一基色插槽，或写入同一常量）。若 `baseColor` 缺失，`diffuseColor` 保持原状、正面回退为常量 `f0` 并记 WARN issue。
- `diffuseGain` 连接验证过的反值插槽（`outTransparencyR`），由 `1 − metallic` 驱动漫反射增益。
- 指数由线性均值与 `split` 比较选择：均值 `>= split` 用 `metal_power`，否则用 `mixed_power`。当前配置下 `0.8` 分界选择 `3.15` 或 `4.5`。
- 一条 WARN issue 报告全部损失：所用 metallic 插槽、反值插槽、均值、指数与分界；基色被同时用于反射正面，而非逐像素 `f0 × (1 − m) + C × m`；低金属度区域会过反射基色；局部金属度/正面混合丢失；未做色彩空间补偿；统计为静态及指数来自配置；以及需复核渲染且不要修改共享贴图。均值低于 `split` 时还会额外记一条低金属度 WARN issue。

**常量均值回退路径。** 反值插槽缺失或未验证、`baseColorWeight` 不是常量 `1`，或统计不可读（不可读时用 `m = 0`）时使用。均值夹紧后按上面的常量公式应用，并记 WARN issue 说明原因以及空间金属度变化、局部反射响应和对贴图编辑的实时响应均丢失。均值低于 `split` 时追加低金属度警示。未经验证的 `outTransparency` 永不连接。不创建辅助、算术、预转换或色彩空间补偿节点，也不修改共享 `file` 节点。

### 从金属度模型源材质反向推断

源配置声明 `metallic_model` 而目标未声明时，转换只读源材质，尝试恢复 `{metallic, baseColor, baseColorWeight}` 覆盖值供普通传递使用。若目标也声明 `metallic_model`，这些恢复值随后交给目标正向近似。任何模板或一致性检查失败都会以 WARN issue 拒绝推断（`reverse inference rejected for {material}: ...`）并返回空覆盖值；普通目标只接收普通映射值（包括基色与权重），不会收到推断的金属度。

**模板检查。** `mode_attr`、`model_attr`、`energy_attr` 必须是无连接常量，并与 `mode_value`、`model_value`、`energy_value` 相差不超过 `1e-4`；`edge` 必须是无连接常量白色，误差不超过 `1e-4`；`exponent` 必须是无连接有限数值；`baseColor` 必须可读为连接或常量 RGB。不满足即拒绝推断。

**常量族。** 由常量指数 `p` 计算 `m = (dielectric_power − p) / (dielectric_power − metal_power)`。只有落在配置参数族内才有效（`p` 在两端点 `±1e-4` 内，`m` 在 `[-5e-4, 1 + 5e-4]` 内；边界值吸附到 `0` 或 `1`）。随后交叉校验：

- 常量 `baseColor = C` 时，`specularFaceColor` 必须无连接且与 `f0 × (1 − m) + C × m` 的误差不超过 `2e-4`。对 `|C_i − f0| > 0.005` 的通道，分别由通道反推的 `m` 值，其极差和均值都必须在 `5e-4` 内与 `m` 一致；所有通道都接近 `f0` 时，正面没有独立金属度证据，只能依赖指数，并记 WARN issue。
- `baseColor` 有连接时：`m = 1`（`1e-4` 内）要求正面连接到同一个源插槽；`m = 0`（`1e-4` 内）时无连接正面必须等于 `(f0, f0, f0)`；中间 `m` 时正面必须为常量，并与使用可读线性化贴图均值的 `f0 × (1 − m) + mean(C) × m` 误差不超过 `2e-4`。统计缺失即拒绝推断；中间贴图情形的 issue 会提示低金属度过反射与局部混合丢失。其他正面连接或不匹配一律拒绝。
- `diffuseGain` 必须是有限常量 `dg >= -1e-4`。`m = 1`（`1 − m <= 1e-4`）时要求 `|dg| <= 1e-4`，恢复 `B = 1` 并记 WARN 说明权重不可观测；否则恢复 `B = dg / (1 − m)`，负值拒绝，微小负值夹紧到 `0`。`|dg| <= 1e-4` 时记零权重 issue，说明零增益本身不是 `m = 1` 的证据；`1 − m <= 1e-2` 时记接近 1 的病态条件警示。

接受常量族推断时返回 `metallic = m`、原 `baseColor`、`baseColorWeight = B`，并以 WARN issue 说明匹配常量参数族、没有历史标记时手工搭建的同公式材质无法区分，以及上述所有提示。

**直接贴图族。** 源 `baseColorWeight` 有连接（模型的漫反射增益接到反值透明度插槽）时，推断步骤为：

1. 从权重连接取得节点，并读取规范候选 `{node}.outColorR` 的统计。
2. 要求统计可读且其 `inverse` 恰等于 `baseColorWeight` 的连接；未验证或不可读时拒绝，不随意恢复其他通道。
3. 把标量均值夹紧到 `[0, 1]`，按 `split` 计算期望指数分支，并要求 `exponent` 在 `1e-4` 内匹配。
4. 要求正面拓扑符合共享基色：`baseColor` 有连接时正面连接必须与之相同；`baseColor` 为常量时正面无连接且与该常量误差不超过 `2e-4`。
5. 返回 `metallic` 为规范 `{node}.outColorR` 连接、原 `baseColor`、`baseColorWeight = 1`。

WARN issue 会报告直接贴图族匹配、手工搭建无法区分，原始金属度输出通道无法从反值插槽唯一恢复（G 或 Alpha 连接也可能产生同一网络，因此假设规范 `outColorR`），以及正向近似损失仍然存在。共享 `file` 节点从不被修改。

### 降级与拒绝规则

- 金属度近似不是精确转换。每次正向近似、回退、损失及被拒绝的反向推断都记 WARN issue，不声称静默精确。
- 不创建金属度辅助节点、预转换贴图、混合/算术节点或补偿节点；只写目标材质属性并连接场景已有插槽。
- 统计仅限验证过的静态 PNG 子集，因此要么走验证后的反值路径，要么按文档带 WARN 回退；不可读金属度输入采用保守 `m = 0`。不支持的格式、动画/UDIM 贴图、调整过或受驱动的文件、打包 RGB 以及未经验证的输出通道都作为反值证据被拒绝。
- 反向推断从不猜测：模板不匹配、mode/model/energy/edge/exponent 非常量、统计缺失、分支不匹配、正面拓扑不符或反值插槽未验证都会拒绝并记 WARN。`m = 1` 时权重不可恢复，假设 `1`；`m < 1` 且增益为零时恢复 `B = 0`；`C ≈ f0` 失去独立证据；接近 1 的 `B` 条件病态。
- 贴图与指数参数均为静态。修改贴图后需要重新转换才能刷新拟合常量。配置的 `split` 与幂指数是经验配置值，不是通用物理标定；实测覆盖范围、偏差和限制记录在[材质验证](../verification/MATERIALS_zh.md)中，本文不重复。

---

<a id="reflection-ior"></a>

## 反射与 IOR

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `specularWeight` | `specularWeight` | `specular` | `refl_weight` | `specular_weight` | `refl_weight` | `reflectionColorAmount` | `—` |
| `specularColor` | `specularColor` | `specularColor` | `refl_color` | `specular_color` | `refl_color` | `reflectionColor` | `—` |
| `specularRoughness` | `specularRoughness` | `specularRoughness` | `refl_roughness` | `specular_roughness` | `refl_roughness` | `reflectionGlossiness` * | `specularRoughness` |
| `specularAnisotropy` | `specularRoughnessAnisotropy` | `specularAnisotropy` | `refl_aniso` | `specular_roughness_anisotropy` | `refl_aniso` | `anisotropy` | `specularAnisotropy` |
| `ior` | `specularIOR` | `specularIOR` | `refl_ior` | `specular_ior` | `refl_ior` | `refractionIOR` | `specularIor` |

`*` 当 `useRoughness = 0` 时，V-Ray glossiness 属性存储的是 `1 - roughness`；条件反转与目标 `useRoughness = 1` 前置条件见[粗糙度](#roughness)。

`specularWeight` 与 `specularColor` 在 `PxrSurface` 上没有目标映射，因此非中性源值会按“未映射源值”提示，除非被联合模型的中性规则抑制（无连接且值为 `1` 或 `(1, 1, 1)`）。`PxrSurface` 的反射正面、边缘与指数由配置的 `metallic_model` 拥有；任一侧声明模型时，这些属性按[金属度](#metallic)的联合路径处理，而不是从源反射控制复制。

`ior` 作为普通标量或连接值传给各材质唯一的 IOR 映射属性，不在渲染器约定之间进行折射率换算。`specularAnisotropy` 也按标量或连接直接传递：当前转换不做无符号/有符号各向异性约定之间的符号换算，也不传递各向异性旋转。若目标属性拒绝写入源值，则产生普通的非关键写入 issue；符号和旋转兼容性限制记录在[兼容性与已知限制](../guide/COMPATIBILITY_zh.md)。

---

<a id="roughness"></a>

## 粗糙度

`roughness`（漫反射粗糙度）与 `specularRoughness` 是两个独立通用属性。所有已映射粗糙度属性都遵循标量/连接传递规则；特殊逻辑是针对某些渲染器在特定模式下以 glossiness 存储属性时的 glossiness→roughness 反转。

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `roughness` | `baseDiffuseRoughness` | `diffuseRoughness` | `diffuse_roughness` | `base_diffuse_roughness` | `diffuse_roughness` | `roughnessAmount` | `diffuseRoughness` |
| `specularRoughness` | `specularRoughness` | `specularRoughness` | `refl_roughness` | `specular_roughness` | `refl_roughness` | `reflectionGlossiness` * | `specularRoughness` |

`*` `VRayMtl` 在 `material.invert` 中为 `specularRoughness`、`coatRoughness` 与 `fuzzRoughness` 声明条件反转，均以 `useRoughness = 0` 为条件。`VRayMtl.roughness`（`roughnessAmount`）是真实 roughness，从不反转。目标 `VRayMtl` 以材质级前置条件设置 `useRoughness = 1`，使目标粗糙度属性按 roughness 解释。

- **反转判定：** 源配置的 `material.invert` 条目可以是 `true`（总是反转）或 `{attribute, value}`（源材质开关属性等于 `value` 时反转）。未映射的通用属性在 DEBUG 忽略；格式不完整或不合法记 WARN 并跳过。读取源开关失败时记 WARN，并按 glossiness 保守启用反转。传递时不修改源材质。
- **常量数值：** 直接计算 `1 - x` 并写入目标。
- V-Ray 的 `useRoughness=0` 时，反射、涂层和 Sheen 的 Glossiness 常量按 `1 - x` 换算，有连接时在目标插槽前各接一个 `reverse`。`useRoughness=1` 时直传，漫反射粗糙度不反转。反转作用于贴图、Ramp 或 CC 传递后的最终标量，使用 `inputX` 和 `outputX`，不修改 `file.invert`。创建或接线失败记录 WARN 和 `issues`。

---

<a id="transmission-opacity"></a>

## 透射、透明与薄壁

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `transmissionWeight` | `transmissionWeight` | `transmission` | `refr_weight` | `transmission_weight` | `refr_weight` | `refractionColorAmount` | `refractionGain` |
| `transmissionColor` | `transmissionColor` | `transmissionColor` | `refr_color` | `transmission_color` | `refr_color` | `refractionColor` | `refractionColor` |
| `opacity` | `geometryOpacity` | `opacity` | `opacity_color` | `geometry_opacity` | `opacity_color` | `opacityMap` | `presence` |
| `thinWalled` | `geometryThinWalled` | `thinWalled` | `refr_thin_walled` | `geometry_thin_walled` | `refr_thin_walled` | `refrThinWalled` | `thinGlass` |

透射权重与颜色按普通标量/颜色规则传递；`transmissionColor`/`transmissionWeight` 是颜色/权重配对，无连接的黑色颜色搭配正权重会把权重归零。除映射这些属性外，不额外尝试物理玻璃模型转换。金属度联合路径对非中性或有连接的 `transmissionWeight` 显式记 WARN issue，因为在该模型上反射与折射控制不能互换。

`opacity` 按普通属性传递：需要时标量广播到 `float3`/`double3` 目标，目标是标量时颜色回退到首通道，已有连接经 `smart_connect` 迁移。不透明度是镂空/RGB 透明度控制，不是通用 Alpha 转换；`PxrSurface` 将其映射为 `presence`，金属度联合路径会对非中性或有连接的 opacity 记显式 WARN issue，因为镂空 presence 与 RGB 不透明度可能不同。`opacity` 不参与 Alpha Is Luminance 扫描，以免改动真实 Alpha 贴图。`thinWalled` 按普通布尔/标量属性传递。

---

<a id="subsurface"></a>

## 次表面散射

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `subsurfaceWeight` | `subsurfaceWeight` | `subsurface` | `ms_amount` | `subsurface_weight` | `ms_amount` | `translucencyAmount` | `subsurfaceGain` |
| `subsurfaceColor` | `subsurfaceColor` | `subsurfaceColor` | `ms_color0` | `subsurface_color` | `ms_color` | `translucencyColor` | `subsurfaceColor` |
| `subsurfaceRadius` | `subsurfaceRadius` | `subsurfaceRadius` | `ms_radius0` | `subsurface_radius` | `ms_radius` | `—` | `—` |
| `subsurfaceScale` | `subsurfaceRadiusScale` | `subsurfaceScale` | `ms_radius_scale` | `subsurface_radius_scale` | `ms_radius_scale` | `—` | `—` |

颜色与权重正常传递，包括颜色/权重黑色归零和 CC 链。目标 `VRayMtl` 处理 `subsurfaceWeight` 时应用 `translucencyMode = 6`（新版 SSS）前置条件，失败为 critical。配置不设置 `sssOn`；后者是 Legacy SSS 开关，不是通用 SSS 总开关。

`VRayMtl` 与 `PxrSurface` 没有半径/缩放映射，并声明[已声明限制](#weights)中的 `subsurface` 限制。散射权重启用或有驱动时转换会报告丢失的控件，未启用时只记信息。源缺少这些属性时使用目标默认值；不创建独立的 FastSSS 材质。`VRayMtl` 的 `builder_prerequisites` 中针对 `subsurfaceColor` 的条目仅属于 Builder，不影响转换。

---

<a id="coat"></a>

## 清漆

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `coatWeight` | `coatWeight` | `coat` | `coat_weight` | `coat_weight` | `coat_weight` | `coatColorAmount` | `—` |
| `coatColor` | `coatColor` | `coatColor` | `coat_color` | `coat_color` | `coat_color` | `coatColor` | `—` |
| `coatRoughness` | `coatRoughness` | `coatRoughness` | `coat_roughness` | `coat_roughness` | `coat_roughness` | `coatGlossiness` * | `clearcoatRoughness` |
| `coatIor` | `coatIOR` | `coatIOR` | `coat_ior` | `coat_ior` | `coat_ior` | `coatIor` | `—` |

`*` 条件 glossiness 反转由 `VRayMtl.material.invert` 控制（`useRoughness = 0`），规则见[粗糙度](#roughness)。颜色/权重配对为 `coatColor/coatWeight`；无连接的黑色 `coatColor` 搭配正权重时权重归零。

`PxrSurface` 只把 `coatRoughness` 映射到 `clearcoatRoughness`，其他清漆控件缺省：非中性未映射值通常按“未映射源值”规则提示。金属度联合路径下，当源 `coatWeight` 是常量 `0` 时，中性抑制规则可省略无连接的 `coatColor`/`coatIor` 提示；非中性或有连接的 `coatWeight` 还会额外产生独立清漆权重不等价的显式 WARN issue。不会为缺失的目标控件合成清漆数据。

---

<a id="fuzz"></a>

## 绒毛

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `fuzzWeight` | `fuzzWeight` | `sheen` | `sheen_weight` | `fuzz_weight` | `sheen_weight` | `sheenColorAmount` | `fuzzGain` |
| `fuzzColor` | `fuzzColor` | `sheenColor` | `sheen_color` | `fuzz_color` | `sheen_color` | `sheenColor` | `fuzzColor` |
| `fuzzRoughness` | `fuzzRoughness` | `sheenRoughness` | `sheen_roughness` | `fuzz_roughness` | `sheen_roughness` | `sheenGlossiness` * | `—` |

`*` `VRayMtl.sheenGlossiness` 与其他 glossiness 控件一样使用 `useRoughness = 0` 条件反转。`fuzzColor`/`fuzzWeight` 是颜色/权重配对；无连接的黑色颜色搭配正权重时权重归零。

`PxrSurface` 映射权重与颜色，但不映射 `fuzzRoughness`；其配置限制（`Cone angle and roughness are not interchangeable.`）在 `fuzzWeight` 有连接、非零或丢失的粗糙度控件有连接时启用；否则每批记一次信息提示。其他未映射的非中性绒毛值遵循通用未映射提示。

---

<a id="emission"></a>

## 自发光

| 通用属性 | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `emissionWeight` | `emissionLuminance` | `emission` | `emission_weight` | `emission_luminance` | `emission_weight` | `—`（折叠） | `glowGain` |
| `emissionColor` | `emissionColor` | `emissionColor` | `emission_color` | `emission_color` | `emission_color` | `illumColor` | `glowColor` |

`VRayMtl` 的 `material.fold_weight` 声明 `emissionColor`：`illumColor` 是折叠后的自发光颜色，没有独立的自发光权重映射。两个 OpenPBR 材质通过 `material.emission_scale` 声明原生除数 `D`：`aiOpenPBRSurface` 读取 `defaultArnoldRenderOptions.nitsPerUnit`（节点缺失默认 `1000`），`RedshiftOpenPBRMaterial` 读取 `redshiftOptions.enableUnits`（开启 `683`、关闭 `1000`，节点缺失默认 `683`），其余材质固定为 `1`。转换读取源和目标的当前场景值并计算 `f = D_target / D_source`，只应用一次；相同渲染器的不同材质同样换算。节点未创建时使用已验证默认值并记录来源；已有节点查询/读取失败、属性缺失或值非法时跳过该材质的发光写入，并记录 WARN 和 `issues`，不把错误值直通；不主动初始化设置节点，也不切换全局单位。每批次共享一次按需读取的设置快照，独立转换重新读取，批次结束或异常时清理（见[配置参考](CONFIGURATION_zh.md#material-emission-scale)）。

- 四种表示组合按[权重、取值与通道规则](#weights)执行：独立 → 独立保留颜色并缩放静态权重（动态权重保留连接，`f ≠ 1` 时告警未应用倍率）；独立 → 折叠直接写入静态 `C × W × f`，权重为 0 置黑，连接颜色仅在有效权重 `W × f = 1` 时精确直通（含 CC），否则保留可用颜色并逐材质报告未折叠的权重、倍率或动态驱动；折叠 → 独立保留颜色，静态纯黑权重为 0，其他常量和连接权重为 `f`；折叠 → 折叠静态写入 `C × f`，连接颜色保留，`f ≠ 1` 时告警未应用倍率。不把强度钳制到 1，不修改共享上游，不重复缩放。
- 不创建 `multiplyDivide` 或任何换算/折叠辅助节点。`PxrSurface → VRayMtl` 的三个丢权重用例（颜色连接 + 静态权重 `0.5`、颜色连接 + 动态权重、静态颜色 + 动态权重）均保留可用颜色和原连接，并记录 WARN `issues`。
- 从折叠 `VRayMtl` 转出到独立目标时，复制颜色并派生目标权重；无法从折叠颜色还原原始独立颜色/权重因子或被静音的贴图。两端都不声明折叠或表示相同时使用普通映射，但仍应用自发光倍率 `f`。
- `emissionColor/emissionWeight` 在两侧均有映射时也是黑色自动归零的颜色/权重配对；贴图或动画当前帧为零时保留驱动，不置黑。转换不对反射衰减、默认高光或极高输入饱和做固定补偿。通用格式中没有其他自发光属性。

---

<a id="normal-bump"></a>

## 法线与凹凸

### 映射与模式模型

`normal_bump` 在属性传递之前由凹凸/法线转换器处理。材质列沿用上文短名。每个配置段要么是独立节点映射，要么是材质属性映射（`is_material_attribute: true`）。

| 配置 / 渲染器 | 凹凸映射 | 法线映射 | 模式开关与值 | Scale（凹凸 / 法线） | 输入（凹凸 / 法线） | 输出（凹凸 / 法线） | 贴图来源（凹凸 / 法线） |
|---|---|---|---|---|---|---|---|
| `maya` | `bump2d` | `bump2d`（共享类型） | `bumpInterp`：`0` 凹凸；`[1, 2]` 法线（`1` 切线，`2` 物体） | `bumpDepth` / `bumpDepth` | `bumpValue` / `bumpValue` | `outNormal` / `outNormal` | `outAlpha` / `outColor` |
| `arnold` | `aiBump2d` | `aiNormalMap`（不同类型） | 类型区分 | `bumpHeight` / `strength` | `bumpMap` / `input` | `outValue` / `outValue` | `outAlpha` / `outColor` |
| `redshift` | `RedshiftBumpMap` | `RedshiftBumpMap`（共享类型） | `inputType`：`0` 凹凸；`[1, 2]` 法线（`1` 切线，`2` 物体） | `scale` / `scale` | `input` / `input` | `out` / `out` | `outColor` / `outColor` |
| `vray` | 材质 `bumpMap` | 材质 `bumpMap`（内嵌） | `bumpMapType`：`0` 凹凸；`[1, 2]` 法线（`1` 切线，`2` 物体） | `bumpMult` / `bumpMult` | `bumpMap` / `bumpMap` | 材质属性，无节点 | `outColor` / `outColor` |
| `renderman` | `PxrBump` | `PxrNormalMap`（不同类型） | 法线开关 `orientation = 0`；无空间映射（仅切线） | `scale` / `bumpScale` | `inputBump` / `inputRGB` | `resultN` / `resultN` | `outAlpha` / `outColor` |

在同时支持切线与物体空间的渲染器（Maya、Redshift、V-Ray）上，`normal_space` 把开关值映射到 `"tangent"` 或 `"object"`；没有空间开关的配置只支持切线。材质属性映射把输入、scale 和模式直接写到目标材质上；独立节点映射创建工具节点。加载器会把 `common` 默认值（`scale`、`file_source`、`default_scale`）合并到缺少这些键的渲染器段。

### 采集与转换

- 采集通过 `BumpReader` 读取源材质，使用 `config/bumpNormal.json` 中配置的节点类型，而不是假定源渲染器节点。节点类型决定渲染器映射；共享节点类型再由模式开关区分凹凸与法线，切线模式和物体模式都算 normal。材质属性输入若模式开关表明该段未启用，则该输入会被忽略。
- 源或目标渲染器没有凹凸/法线配置，或目标模式没有映射时，记 SKIP 并返回，不产生 issue。找不到源凹凸/法线数据时也记 SKIP。采集到源数据但没有可用输入连接时记 WARN issue `Bump/Normal conversion skipped: no input connection; check embedded texture paths`（空内嵌路径情形除外）。
- 源与目标渲染器不同 → 创建目标凹凸或法线节点。同渲染器 → 复用源节点：找到连接的源节点，按其实际类型解析配置输出（含内嵌节点的 `extra_nodes` 输出），再把该输出连接到目标材质的 `normal_bump` 属性。同渲染器复用不复制节点。
- 独立 → 独立：以 `cmds.shadingNode(..., asUtility=True)` 创建 `{source_node}_{renderer_short_name}{Bump|Nrm}`；复制源 scale，经 smart 连接把源输入插件接到目标输入，写入目标法线空间/模式开关，并把目标输出接到目标材质的 `normal_bump` 属性。节点创建、scale 写入、模式设置、输入或输出连接失败均为 critical，材质失败；已创建节点留在场景。
- 独立 → 内嵌：把输入、scale、模式直接写入目标材质，保留旧源节点。
- 内嵌 → 独立：读取源材质的映射输入、scale、模式，创建并连接目标节点。内嵌 → 内嵌：只写目标材质属性。
- **法线空间保持：** 转换前，若已显式读取到的源空间为 `object` 且目标映射没有任何受支持空间，记 WARN issue，说明物体空间法线不可表示并会使用目标默认空间。目标映射声明了显式模式开关时，`normal_space` 表把受支持空间映射到开关值；若源空间已显式读取但目标表没有对应条目，则写入有效模式值，并记 WARN issue `{node}: {space}-space normal not supported by this target; wrote mode {value!r}`。目标开关没有 `normal_space` 表时，显式切线空间源也会出现该提示。没有模式开关的映射，或没有读取到源空间的情况（例如不同类型源节点），不会写该开关，也不会产生该提示。
- 命名使用 `renderers.json` 中的渲染器级 `short_name`（回退为渲染器 ID），不使用材质后缀。

### 内嵌路径法线节点

法线映射可声明带 `path` 的 `extra_nodes` 条目，用于贴图路径存于节点内部而非上游连接的情况。当前 Redshift 的 `RedshiftNormalMap` 条目使用 `path: tex0`、`output: outDisplacementVector`、`scale: scale`，并从法线映射继承 `file_source`。

- 检测会把此类节点直接归为 normal 模式。`tex0` 为空时记 SKIP 且不创建节点。
- 物化时尽量复用已有 `file` 节点：名称是 `tex_{node}`（或该前缀加数字）、`fileTextureName` 匹配且所有权标记 `mcEmbeddedSource` 指向同一旧节点的已标记节点，只要 UV 链完整就优先复用；已标记但 UV 链损坏的节点会尝试修复。未标记节点仅在名称、路径和完整 UV 链都匹配时复用。UV 链完整指 `P2D_CONNECTIONS` 中全部连接（`place2dTexture` 的变换/过滤属性以及 `outUV -> uvCoord`、`outUvFilterSize -> uvFilterSize`）都由一个 `place2dTexture` 驱动。
- 没有可复用 `file` 时，先复用连接到旧节点 `uvCoord` 的 `place2dTexture`，否则创建 `p2d_{legacy_node}`；随后以 `shadingNode("file", asTexture=True)` 创建 `tex_{legacy_node}`，写入字符串标记属性 `mcEmbeddedSource`（尽力而为，标记失败只记 WARN 并回退到名称/路径/UV 匹配），写入 `fileTextureName`，并建立全套 `P2D_CONNECTIONS`。
- 读取 `path`、创建 file、写入 `fileTextureName`、查找/创建 place2d 节点或任一 place2d→file 连接失败均为 critical，材质以凹凸/法线失败结束；失败前已创建的节点保留。批次/单次转换作用域内的 file 索引（`reset_index()`）避免同批重复物化。
- 不复制 `repeats`、`wrap`、`uvSet`、`flipY`、`unbiasedNormalMap` 等变换属性，也不给物化出的 file 设置色彩空间。按约定，`RedshiftNormalMap` 为切线空间。

---

<a id="displacement"></a>

## 置换

置换挂在 shading engine 上而非材质上。主属性循环跳过 `displacementScale` 与 `displacementTexture`；置换转换器使用已枚举的源 SG 列表逐个 SG 处理。跨渲染器转换在任何 SG 被触碰前准备好全部替换节点，并把它们与表面接线放在同一着色引擎事务中提交。同渲染器转换保持 SG 上的置换不变。

| 材质配置 | 配置节点类型 | 贴图输入 | Scale 属性 | 输出属性 | 向量输入 |
|---|---|---|---|---|---|
| `aiOpenPBRSurface`、`aiStandardSurface` | `displacementShader` | `displacement` | `scale` | `displacement` | — |
| `RedshiftMaterial`、`RedshiftOpenPBRMaterial`、`RedshiftStandardMaterial` | `RedshiftDisplacement` | `texMap` | `scale` | `out` | — |
| `VRayMtl` | `displacementShader` | `displacement` | `scale` | `displacement` | — |
| `PxrSurface` | `PxrDisplace` | `dispScalar` | `dispAmount` | `outColor` | `dispVector`、`modelDispVector` |

### 源数据采集

对每个源 SG，先由源渲染器的 `displacement_slot` 解析源置换插槽（回退标准 `displacementShader`）。第一条入向连接（只查入向）给出源置换节点，再按源材质配置的置换输入/scale 属性解析。Scale 属性不存在时默认 `1.0`；读取失败记非关键 scale issue 并保持 `1.0`。配置的向量输入若存在且有连接或非零，记 WARN issue 说明向量置换被省略、仅支持标量置换；向量输入查询失败为 critical。若 SG 上没有置换节点，转换会检查源材质自身配置的置换贴图属性：材质属性不存在表示没有置换；存在但查询/读取失败为 critical；有连接时使用它，scale 取材质级 scale 属性（缺省 `1.0`）。有源置换节点但没有贴图连接时跳过。任何源读取失败均为 critical（`failed to read source displacement data`）。

### 规则与目标节点创建

- 目标配置没有 `node_type` 或没有 `displacementTexture` 映射时，有效的源置换会记非关键 WARN issue（`valid source displacement was not converted`），不创建任何节点。
- 源和目标都配置为 `displacementShader` 时走 Maya 原生置换路径：转换不做任何操作，保留 SG 上的原生节点。若有效的原生源置换接在与目标插槽不同的插槽上，记 WARN issue 说明它仍留在源插槽。
- 目标使用 `displacementShader` 而源使用真实节点类型时，当前转换会创建原生 `displacementShader` 节点（`cmds.shadingNode(..., asUtility=True)`），把复制来的贴图接到 `displacement`、写入 `scale`，再把其 `displacement` 输出接到目标 SG 置换插槽。目标配置真实节点类型时创建对应节点。
- 每个 SG 在创建节点前先检查目标置换插槽：读取失败为 critical（`refusing to overwrite an unknown network`）；插槽已连接除源置换节点之外的节点时，准备阶段以 `refusing to overwrite ... connected to unrelated node ...` 关键失败。还会检查源贴图上游历史是否匹配其他渲染器的 `native_patterns`：匹配时跳过该 SG 并记 WARN `native displacement pattern cannot be transferred safely`，历史查询失败为 critical。这些检查都发生在任何 SG 改接之前。
- 目标节点命名为 `{source_material}_{renderer_short_name}Disp`。同一材质内，源 `(texture_plug, scale)` 键相同的 SG 共用同一个目标节点；键不同的 SG 分别创建节点。
- 贴图经 `smart_connect` 接到目标输入，失败为 critical 并中止置换准备。目标 scale 写入失败为非关键问题：记 WARN issue，节点保留默认强度。目标输出选择先试配置的输出属性，再按 `outDisplacement`、`out`、`outColor` 回退；没有可用输出为 critical。节点创建失败为 critical。即使后续准备失败，已创建的节点也留在场景中。
- 准备阶段返回 `DisplacementPlan`（`entries` 含 `{sg, node, output}`，以及 `slots`、`source_slots`、`source_nodes`、`issues`、`critical`、`skipped`）。若 `plan.ok` 为 false，材质在改动任何 SG 之前以 `displacement conversion failed` 失败。

### 提交、插槽归属与清理

`apply(plan)` 逐项以 `force=True` 把 `{node}.{output}` 接到目标 SG 插槽，并记录每个实际写入的 `(sg, slot)`。若旧源置换位于与目标插槽不同的插槽且源节点已知，则查询旧插槽入向连接，只断开属于该源节点的插头，并记录这些写入对。查询或断开失败算提交失败。源和目标共用同一插槽时，强制新连接直接替换旧连接；旧连接仍保留在提交前快照中，供回滚恢复。旧源置换节点从不删除。置换提交失败参与表面事务的已触碰插槽回滚。

---

<a id="texture-sharing"></a>

## 纹理共享与 Alpha Is Luminance

### 共享网络与源网络保留

属性传递不复制位图贴图。目标材质直接复用有连接的源插头，因此源与目标共享同一批 `file` 和工具节点；修改共享贴图会影响所有使用它的材质。内嵌路径法线的物化是转换中唯一会创建 `file` 和 `place2dTexture` 节点的步骤；金属度统计只读取既有文件。旧源材质、凹凸/法线节点、CC 节点和置换节点保留在场景中；后续阶段失败时新目标材质也保留。

跨渲染器 CC 替换是唯一会改写既有共享网络的操作：它把源 CC 的全部下游消费者重定向到替换节点，并断开旧 CC 输入，因此共享该 CC 的未选中材质外观也可能变化。同渲染器转换不替换该链。CC 可能共享时请先保存场景。

### Alpha Is Luminance 策略与执行

Alpha Is Luminance 是提交后的非关键修正，仅当 `converted` 为 true（包括没有着色引擎的浮动材质）时执行。目标渲染器是否执行由 `config/renderers.json` 的 `alpha_is_luminance` 控制（缺省 `true`；当前注册表为 `redshift` 与 `renderman` 设为 `false`，`arnold`/`vray` 沿用 `true`）。为 `false` 时在任何查询之前跳过，只记 DEBUG，不计入 issue。此外，若**源**配置声明非空 `metallic_model`（严格非空 dict）且为跨渲染器转换，也会在 DEBUG 跳过该修正，避免修改被金属度统计读取的共享源贴图；同渲染器转换不跳过。

执行时：

1. 扫描目标配置中实际映射的目标材质属性，相同目标插槽只查一次。跳过未映射属性和通用属性 `opacity`、`displacementScale`、`displacementTexture`（使真实不透明度/Alpha 与置换贴图豁免）。插槽不存在则跳过；插槽存在性查询失败记非关键 issue。
2. 从每个存在的目标插槽向上游递归追踪入向插槽，最大深度 10，并维护已访问节点集合；可穿过 CC、ramp、layeredTexture、凹凸等中间节点。遇到某节点的 `*.outAlpha` 且该节点有 `fileTextureName` 属性时，即识别为源 `file` 节点。追踪失败记 WARN；达到深度限制记 DEBUG。
3. 对找到的 file 节点查询 `alphaIsLuminance`：属性不存在时不写入；已启用记 DEBUG；为 false 时用 `setAttr` 开启，并为每个新开启节点记 INFO。查询或写入失败记 WARN 并追加非关键 issue `{common_attr}: alphaIsLuminance not enabled`；整个修正抛出异常时捕获并报告 WARN issue `alphaIsLuminance fix failed: ...`。
4. 修正不会解锁属性或断开驱动。属性被锁定或由输入连接驱动时，开启失败并上报。开启共享 `file` 节点可能影响其他使用其 `outAlpha` 的材质，转换仍会记录该改动。多个通用属性映射到同一目标插槽时，每个目标插槽只追踪一次。

---

<a id="shading-engine"></a>

## 着色引擎接线

### 着色引擎枚举与插槽解析

从源材质配置的输出属性（`material.output`，缺省 `outColor`）出发，按类型 `shadingEngine` 查询连接来枚举着色引擎；重复 SG 名称去重并保留首次出现顺序。查询异常会在创建目标材质之前中止，并设 `reason` 为 `failed to enumerate shading engines`。枚举数量写入 `ConversionResult.total_sgs`。

`config/renderers.json` 可声明互不相同的 `surface_slot` 与 `displacement_slot` 属性名（缺省为 `surfaceShader` 与 `displacementShader`）。当前 RenderMan 条目使用 `rman__surface` 与 `rman__displacement`；其余条目使用默认值。对每个 SG，若 SG 上存在渲染器的首选插槽则使用它，否则回退标准 Maya 插槽并记 DEBUG。无效插槽配置同样回退标准插槽。快照、冲突检测与回滚覆盖每个 SG 的源首选插槽、目标首选插槽、两个标准插槽以及置换插槽。

### 事务提交顺序

1. 解析每个 SG 的 `slot_map`（`source_surface`、`target_surface`、`source_displacement`、`target_displacement`）。存在置换计划时使用计划的目标插槽。
2. **改写前快照。** 读取每个目标 SG 所有相关插槽的第一条入向连接（`cmds.listConnections(..., source=True, destination=False, plugs=True)`）。任一插槽不可读时，在改接之前中止：写入 `sg_failures` 条目，`wired = 0`，`converted = false`，`reason` 为 `failed to snapshot shading engine wiring`，场景不改动。已创建材质保留，并被归类为 `unwired`。
3. **改写前拒绝无关连接。** 每个 SG 的目标表面插槽已有连接时，只有属于 `source_mat` 或 `new_mat` 才允许，否则把冲突加入 `sg_failures`。对已准备置换的 SG，其目标置换插槽已有连接时，只有属于源置换节点或计划替换节点才允许（源归属取自计划或提交前源插槽快照）。任何冲突都以 `refusing to overwrite unrelated shading engine connection` 中止，`wired = 0`，`converted = false`，不改动任何 SG，新材质保留并归类为 `unwired`。
4. **逐 SG 提交表面。** 以 `force=True` 把 `{new_mat}.{material.output}` 接到目标表面插槽，记录已接线 SG，并把 `(sg, target_surface_slot)` 加入已触碰集合。然后遍历该 SG 快照中其余插槽：若原连接源节点恰为 `source_mat`，断开该连接并把 `(sg, slot)` 加入已触碰集合。属于无关节点、其他渲染器插槽或其他材质的连接永不断开。失败按 SG 记录，并继续处理其余 SG 以报告更多失败。
5. **表面无失败时提交置换。** 按[置换](#displacement)应用置换计划，收集失败和所有实际写入的 `(sg, slot)` 对；若表面已有失败，则不应用置换。
6. **任一提交失败即回滚。** 只恢复本次提交实际触碰过的 `(sg, slot)` 对，使用第 2 步的快照。写入 `sg_failures`、`wired_before_rollback`（表面连接成功过的 SG 数），设 `wired = 0`、`converted = false`、`reason = "shading engine commit failed"`。完全恢复则 `restored` 为 true；恢复出错记 ERROR 并置 false。详见[事务、回滚与 Undo](#transactions-undo)。
7. **成功。** 设 `converted = true`、`wired = len(wired_nodes)`。没有着色引擎时转换仍成功、`wired = 0`，记 WARN `No shading engine connected`，不算 unwired 失败。每个 SG 要么已接线，要么失败时由回滚把所有已触碰插槽恢复为提交前接线；`partially_wired` 是保留的结果属性，当前原子提交不会产生该状态。

无关目标插槽冲突、快照不可读与提交失败均是单材质失败，绝不覆盖或恢复未触碰的插槽。`sg_failures` 元素是字典 `{"sg": 名称, "reason": 文本}`。

---

<a id="transactions-undo"></a>

## 事务、回滚与 Undo

### 单材质隔离与 CC 边回滚

每个材质对应一个 `ConversionResult`。材质处理前开启 CC 边事务；成功（`converted == true`）时提交 CC 事务，任何失败或异常按逆序回滚：

- 以强制连接恢复原 `old_src -> dst` 边，替换掉指向替换节点的连接。
- 恢复被断开的旧 CC 输入连接。
- 从批次复用缓存移除本材质新增的源→目标映射，并从已生成目标集合移除生成的目标节点；失败的目标 CC 不会再复用，但节点本身仍留在场景中。

回滚失败追加到 `ConversionResult.rollback_failures`，记 ERROR，令 `restored = false`，并在已有 `reason` 后追加 `CC edge rollback failed`（无其他原因时直接作为原因）。若确实存在 CC 边改动、全部恢复成功且没有 SG 失败，则置 `restored = true`。转换过程中抛出的异常也会先执行该回滚，再由 `MaterialConverter.convert` 重新抛出；批处理模式会把它捕获为失败结果。同批此前已成功的材质保留其已提交的 CC 转换。

### 着色引擎回滚

提交前快照是唯一的恢复来源，且只恢复本次 `touched_slots` 记录的插槽。快照值原本是连接时，以 `force=True` 重新连接原上游插头；原本为空时，断开该插槽当前连接的所有上游插头，使其恢复为空。恢复失败记 ERROR 并令 `restored = false`。`wired_before_rollback` 保留失败前已成功接线的表面 SG 数，`wired` 始终上报为 `0`。同一失败材质的 CC 边回滚独立执行，并可能追加自己的失败细节。

### 批处理与 Undo

`MaterialConverter.convert_all(materials, target_node_type, on_progress=None)`：

- 启动批次 CC 状态（清除上次复用和单材质问题缓存），重置凹凸/法线 file 索引，清空批次内限制提示去重，打开一个 Maya Undo chunk（`cmds.undoInfo(openChunk=True)`），并以 `texture_stats_scope` 提供批次级统计缓存；
- 每个材质在独立 logger 作用域内经 `_convert_one_safe` 执行：节点识别失败生成 skipped 结果；源节点已等于目标类型时以 SKIP 跳过；逃出 `convert()` 的异常变为失败结果，原因 `conversion raised: ...`；其余结果原样返回；
- 每处理一个材质后，在调用线程调用 `on_progress(done, total, result)`；回调异常记 WARN 并被忽略；
- 在 `finally` 中清除批内状态、批次 CC 状态与凹凸 file 索引，并关闭 Undo chunk。打开或关闭 chunk 失败记 WARN，不中止转换。

批处理中成功和失败的场景改动都位于这一个 Undo chunk 内，一次 Ctrl+Z 即可撤销整批（新材质与新节点、CC 重接、SG 重连）。单材质回滚仍会把失败前创建的新目标材质、CC 节点和置换节点留在场景中，只是不接线。独立 `convert()` 本身不打开 Undo chunk。贴图统计作用域只包裹 `convert_all`（以及 Builder 批量构建）；独立转换读取统计时不跨操作缓存。

### 结果模型与分类

`ConversionResult` 字段：`material`、`new_material`、`created`、`converted`、`wired`、`total_sgs`、`skipped`、`reason`、`issues`、`sg_failures`、`restored`、`wired_before_rollback`、`rollback_failures`。属性：

- `unwired`：`total_sgs > 0 and wired == 0 and bool(sg_failures)`；
- `partially_wired`：`total_sgs > 0 and 0 < wired < total_sgs`（保留，当前原子提交回滚不可达）；
- `has_issues`：`issues` 非空。

`summarize_results()` 返回 `{"converted", "skipped", "failed", "unwired", "partial_wired", "with_issues"}`。分类顺序：`skipped` 计入跳过；否则 `unwired` 同时增加 `failed` 与 `unwired`（作为失败的子类优先于普通失败判定）；否则 `not (created and converted)` 计入 `failed`；否则计入 `converted`，若存在 issues 再计入 `with_issues`。`partial_wired` 只对已转换的部分接线结果计数。

| 结果情形 | 结果字段 / 分类 |
|---|---|
| 完全成功且无 issue | `created=true`、`converted=true`、`wired=total_sgs`、非 skipped；计入 `converted` |
| 成功但带降级 | 同上且 `issues` 非空；计入 `converted` 与 `with_issues` |
| 浮动材质（`total_sgs=0`） | `created=true`、`converted=true`、`wired=0`、无 `sg_failures`；计入 `converted`，记 WARN；仍执行 Alpha Is Luminance |
| 跳过 | `skipped=true`，原因说明已是目标类型或批处理中识别失败；计入 `skipped`，不算失败 |
| 创建前失败 | `created=false`、`converted=false`、设置 `reason`；计入 `failed`；无 SG 回滚 |
| 创建后、提交前失败 | `created=true`、`converted=false`、设置 `reason`；计入 `failed`；有改动的 CC 边回滚，新节点保留 |
| 快照/冲突/提交导致 unwired | `created=true`、`converted=false`、`total_sgs>0`、`wired=0`、`sg_failures` 非空；计入 `failed` 与 `unwired`；`restored` 报告回滚，`wired_before_rollback` 在适用时报告部分接线 |

---

<a id="warnings"></a>

## 告警、Issue 与结果

共享 `TransferOutcome` 契约含 `ok`、`issues`、`critical`、`unsupported`（`bool(outcome) == ok`）。通道模块把非关键降级追加到 `issues`，把致命失败追加到 `critical`；`ConversionResult` 把模块 issues 汇入 `result.issues`，非空 `critical` 转为材质失败。日志通过结构化 logger 记录，带 source、材质、目标及节点上下文；所有捕获的异常都必须记录或上报，不得静默吞掉。

### 关键失败（critical）

关键失败设 `converted = false`、给出 `reason`、阻止新 SG 接线（或将其回滚），并回滚该材质已做的 CC 边改动，同时写 ERROR 日志。来源包括：

- 源/目标材质类型未知、属性采集失败、直接转换中的源识别失败（批处理把识别失败归为 skipped）、SG 枚举失败、目标材质创建失败、材质级或属性级前置条件失败；
- 凹凸/法线采集失败、节点/属性创建或关键接线失败、scale/模式写入失败，以及内嵌路径法线的关键物化失败；
- CC 目标模式配置/选择、目标模式开关写入/回读/验证、目标 CC 节点创建、出向边快照/重定向/断开失败、CC 输入查询/读取/写入/验证/连接失败、`unsupported_mask`、`output_role_missing`、旁路缺少输入、派生参数组恢复失败（`recovery_failed`）；
- 置换源读取失败、目标插槽查询/无关归属冲突、外来模式历史查询失败、节点创建失败、贴图连接失败、无可用输出属性；
- SG 快照读取失败、无关目标插槽冲突、表面或置换提交失败，以及回滚失败上报。

### 非关键 issue 与 WARN

非关键 issue 追加到 `result.issues`、记 WARN；当 SG 提交成功时 `converted` 仍为 true，材质计入 `with_issues`。类别包括：

- 未映射的非中性源值（`no target mapping; source value omitted`）、启用中的已声明限制，以及非关键属性失败（目标插槽缺失、查询/写入失败、非有限标量、不支持的值类型）；
- 自发光 `emission_scale` 设置读取失败/缺失/非法时跳过发光写入；未应用的静态/动态权重、自发光倍率或丢失的动态驱动；Glossiness 反转节点创建或接线失败；
- 上游历史中发现其他渲染器的 `native_patterns`（`Native pattern ... may not evaluate in ...`）与无法检查的上游模式；有效源置换未转换、向量置换被省略、置换 scale 读取/写入失败、外来模式导致位移跳过、原生置换留在不同插槽、目标无空间开关时的物体空间法线，以及凹凸/法线缺少输入连接；
- CC 源模式未知/读取失败/受驱动、源参数读取/解码/守卫/算法失败、普通目标参数写入/回读/范围失败、派生动作保护与 CC 输出旁路（`target_cc_missing`）、不支持的间接/串联 CC 链（保持未转换且目标通道未接线）；
- Alpha Is Luminance 开启失败或修正过程异常。

### SKIP、DEBUG 与 INFO

已知无操作时记 SKIP 或 DEBUG，而不转为 issue：批处理中已是目标材质、缺少凹凸/法线配置或映射、没有源凹凸/法线数据、内嵌法线路径为空、没有源置换、置换没有 SG、没有源映射数据、CC 中性参数（DEBUG）以及已连接且相同的连接。渲染器 `alpha_is_luminance=false` 与金属度跨渲染器守卫只记 DEBUG，不加 issue。未启用的限制提示每批记一次 INFO；自发光设置快照确认来源（场景值或节点缺失的已验证默认值）每快照记一次 INFO；开启 Alpha Is Luminance 及成功的 CC/SG/阶段切换记 INFO；逐属性成功值通常记 DEBUG。

### 去重与缓存

CC issue 在单个材质内按 `(源 CC 节点, 目标渲染器, 参数或开关, 原因码)` 去重。`begin_material()` 清空单材质问题存储、源条目和事务状态，但保留批次 CC 复用；`begin_batch`/`end_batch`（以及 `reset`）清空复用与问题缓存。失败的目标 CC 不进入批次复用缓存。限制信息提示按批去重；启用中的材质问题按材质分别记录。自发光场景设置按需读取，每批次共享一次快照（同一设置只读一次），独立转换重新读取；快照在批次/转换结束或异常时清理，设置错误按材质记录 issue 而不作为批次级缓存错误掩盖其他材质。批次贴图统计缓存以 `(路径, srgb)` 为键并在作用域结束时清空。批次汇总日志会针对 `unwired`、`partial_wired`、`with_issues`、`failed` 以及“先接线后回滚”的部分 SG 情况输出 WARN 计数。实测验证条件、误差和适用范围记录在[材质验证](../verification/MATERIALS_zh.md)与颜色校正参考中，不属于转换器行为。

---

<a id="related-documents"></a>

## 相关文档

| 主题 | English | 简体中文 |
|---|---|---|
| 项目首页 | [README.md](../../README.md) | [docs/README_zh.md](../README_zh.md) |
| 配置与校验 | [CONFIGURATION.md](CONFIGURATION.md) | [CONFIGURATION_zh.md](CONFIGURATION_zh.md) |
| 颜色校正转换 | [COLOR_CORRECTION.md](COLOR_CORRECTION.md) | [COLOR_CORRECTION_zh.md](COLOR_CORRECTION_zh.md) |
| 兼容性与已知限制 | [COMPATIBILITY.md](../guide/COMPATIBILITY.md) | [COMPATIBILITY_zh.md](../guide/COMPATIBILITY_zh.md) |
| 材质验证 | [MATERIALS.md](../verification/MATERIALS.md) | [MATERIALS_zh.md](../verification/MATERIALS_zh.md) |
| 本文档 | [CONVERSION.md](CONVERSION.md) | [CONVERSION_zh.md](CONVERSION_zh.md) |
