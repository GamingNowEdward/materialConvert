# 配置参考

**简体中文** | [English](CONFIGURATION.md)

**文档首页：** [README](../README_zh.md) | [English README](../../README.md)

**相关文档：** [转换规格](CONVERSION_zh.md) · [English](CONVERSION.md) | [颜色校正转换规格](COLOR_CORRECTION_zh.md) · [English](COLOR_CORRECTION.md) | [兼容性与已知限制](../guide/COMPATIBILITY_zh.md) · [English](../guide/COMPATIBILITY.md)

本文按当前 `config/` 下的 JSON 文件、离线 `schema`、`ConfigLoader` 和消费代码说明全部配置字段。所有渲染器使用同一套配置结构和转换路径，本文不按渲染器拆分章节；示例使用合成的 `example` / `Example*` 名称，仓库中的实际 JSON 遵循相同 schema。

<a id="configuration-system"></a>
## 1. 配置体系

### 数据流

<a id="data-flow"></a>

```text
源材质属性 → [源材质 JSON：属性、凹凸/法线、置换、CC] → 通用格式
          → [目标材质 JSON：属性、凹凸/法线、置换、CC] → 目标材质属性
```

- **属性与联合金属模型**以 `config/material/common.json` 的通用属性名为中间契约；源配置把 Maya 原生属性翻译成通用名，目标配置再把通用名翻译回原生属性。
- **凹凸/法线、置换、颜色校正（CC）**分别由 `config/bumpNormal.json`、材质 JSON 的 `displacement` 块和 `config/colorCorrection/` 驱动；转换器按源节点类型识别源配置，按 `renderer` 标识查找目标配置。
- **Material Builder / Batch Builder** 使用同一套材质 JSON、`bumpNormal.json`、CC 默认目标、`builder_naming.json` 以及 `texture_channels.json` 构建网络。
- **Colorspace 自动匹配**使用 `texture_channels.json`、`colorSpace.json` 和所有材质 JSON 的属性映射，计算角色后再解析为 Maya 实际可用的色彩空间名称。
- Python 业务代码不硬编码渲染器名称、节点类型或渲染器专属属性分支；这些标识和策略由 JSON 声明。通用算法、Builder 通道策略、Maya `file` + `place2dTexture` 纹理链和 CC 编解码仍由代码实现。

### 配置文件总览

<a id="config-files"></a>

| 文件 | 作用 | 缺失或错误时的加载行为 |
|---|---|---|
| `config/renderers.json` | 渲染器注册表：合法标识、命名缩写、Alpha Is Luminance 策略、原生分组、着色引擎插槽、外来节点兼容提示 | 记录 ERROR 并原子拒绝整套注册表；依赖注册表的材质、`bumpNormal.json` 与 CC 配置不发布，不退回内置名单，也不产生级联 unknown renderer 报错；`material/common.json`、`builder_naming.json`、`colorSpace.json`、`texture_channels.json` 仍加载 |
| `config/material/common.json` | 通用属性名与颜色-权重配对 | 加载器读取失败会记录 ERROR 并抛出异常；离线校验报告文件缺失或 JSON 错误 |
| `config/material/<NodeType>.json` | 单个材质类型的元数据、属性映射、前置条件、反转、权重折叠、限制、置换与联合金属模型 | 单个文件无效（渲染器未注册/原生、转换规则错误等）时记录 ERROR 并跳过该材质；`node_type` 重复时按排序后的文件顺序保留首个，后续记录 ERROR |
| `config/bumpNormal.json` | 各渲染器的凹凸/法线节点映射及 `common` 默认值 | 无该渲染器段时跳过凹凸/法线处理；未知渲染器或非原生段缺少对应材质配置时记录 ERROR 并跳过该段；文件缺失或 JSON 语法错误会导致加载失败 |
| `config/colorCorrection/common.json` 与 `<node_type>.json` | CC 通用参数与各 CC 节点的模式、编码、算法、范围和派生输出 | 任意校验错误都会记录 ERROR 并拒绝整个 CC 目录（不发布部分索引）；所有 CC 节点不再被识别 |
| `config/builder_naming.json` | Builder 节点命名前缀/后缀、快速选择集前缀、layeredTexture 与 ramp 初值 | 加载器缺失时保留空命名表（Builder 无法正常建节点）；离线校验报告文件缺失 |
| `config/texture_channels.json` | 纹理文件扩展名、忽略词、通道别名与通道属性 | 加载器缺失时返回空通道表；扫描器加载失败会记录 ERROR 并抛出；离线校验报告文件缺失 |
| `config/colorSpace.json` | 色彩空间角色到 Maya 色彩空间名称别名的映射，以及通道驱动使用的属性角色关键词 | 加载器缺失时保留空配置，所有角色无法解析（结果为 `INVALID`）；当前离线 schema 不校验该文件 |

完整校验覆盖范围见[校验](#validation)。

### 加载顺序与发布规则

<a id="loading-rules"></a>

`ConfigLoader` 按以下顺序加载并发布配置：

1. **渲染器注册表**：原子校验；失败时记录错误，不发布材质、凹凸/法线与 CC 配置。
2. **材质通用属性表**：读取 `material/common.json` 的 `color_weight_pairs` 与各分组键名。
3. **材质配置**（仅注册表有效时）：按文件名排序逐个读取；未知或原生 `renderer`、无效转换规则的文件被跳过并记录 ERROR；重复 `node_type` 保留排序首个。
4. **凹凸/法线配置**（仅注册表有效时）：`common` 段作为默认值合并到各渲染器段；未知渲染器或非原生且没有材质配置的段记录 ERROR 并跳过。
5. **颜色校正配置**（仅注册表有效时）：先对整目录做结构与语义校验，通过后建立两个索引：`cc_by_node_type`（源节点识别，包含非默认目标节点）和 `cc_target_by_renderer`（每渲染器唯一 `default_target`）；任一错误则整目录拒绝。
6. **Builder 命名、色彩空间、纹理通道**：独立加载，不依赖注册表。

加载器对缺失注册表信息的安全回退为：节点命名缩写回退为 renderer ID，`alpha_is_luminance` 视为 `true`，着色引擎插槽回退为 `surfaceShader` / `displacementShader`。

---

<a id="renderer-registry"></a>
## 2. 渲染器注册表

`config/renderers.json` 是合法渲染器标识与渲染器级策略的单一来源（示例见 [`config/renderers.json`](../../config/renderers.json)）。

### 结构

```json
{
  "renderers": {
    "example": {
      "short_name": "ex",
      "alpha_is_luminance": false
    },
    "example_slots": {
      "short_name": "exs",
      "surface_slot": "custom__surface",
      "displacement_slot": "custom__displacement",
      "native_patterns": ["CustomTexture", "CustomMix"]
    },
    "example_native": {
      "native": true
    }
  }
}
```

### 字段

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| 顶层对象 | object | 是 | 无 | 只允许 `renderers` 一个字段；其他顶层字段报 ERROR |
| `renderers` | object | 是 | 无 | 非空对象，键为渲染器标识；不允许空对象 |
| `renderers.<id>` | object | 是 | 无 | 渲染器条目，可为空对象 `{}`；ID 必须为非空字符串，且不能是保留名 `common` |
| `short_name` | string | 否 | renderer ID | 渲染器级节点命名缩写；声明时必须为非空字符串 |
| `alpha_is_luminance` | boolean | 否 | `true` | 转换成功后是否对目标材质上游纹理执行 Alpha Is Luminance 自动开启 |
| `native` | boolean | 否 | `false` | 是否为 Maya 原生分组；原生分组无独立材质配置，不能用作 `material.renderer` |
| `surface_slot` | string | 否 | `surfaceShader` | 着色引擎（SG）表面插槽；必须是合法简单标识符（`str.isidentifier()`） |
| `displacement_slot` | string | 否 | `displacementShader` | SG 置换插槽；必须是合法简单标识符 |
| `native_patterns` | array of string | 否 | `[]` | 跨渲染器转换时需要提示兼容风险的上游节点类型列表；项必须为唯一、合法的简单标识符 |

### 规则与消费行为

- **类型严格**：布尔字段只接受 JSON `boolean`，不接受字符串或数字；未知字段一律 ERROR；重复 JSON 键（顶层、渲染器 ID、条目内部字段）无论值是否相同均 ERROR，并原子拒绝整个注册表。重复键检查仅 `renderers.json` 具备，其他文件不做同等检查。
- **插槽规则**：`surface_slot` 与 `displacement_slot` 不可相同，且 `surface_slot` 不可为 `displacementShader`、`displacement_slot` 不可为 `surfaceShader`。转换器与 Builder 在 SG 上优先使用专用插槽，属性不存在时回退标准插槽（Builder 回退记 WARN，转换器记录 DEBUG 级别的回退信息）。
- **已注册未引用**：允许注册尚无材质或节点配置的渲染器，不报错，便于分步添加。
- **交叉引用**：材质 `material.renderer`、CC 文件的 `renderer`、`bumpNormal.json` 的渲染器段都必须使用已注册 ID。`native: true` 分组可以出现在 CC 和 `bumpNormal.json` 中且不要求材质配置；非原生渲染器的 CC 节点和 `bumpNormal.json` 段必须至少有一个同 `renderer` 的材质配置。一个渲染器可以有多个材质和多个 CC 节点，但每个渲染器在 CC 配置中必须恰好有一个 `default_target: true`。
- **命名缩写**：转换生成节点时使用渲染器级 `short_name`：凹凸/法线 `{源节点}_{short}{Bump|Nrm}`，CC `{源CC}_{short}`，置换 `{源材质}_{short}Disp`。缺失时使用渲染器 ID。它与材质 JSON 的 `material.short_name`（转换后材质名称后缀）是不同概念，互不替代；Builder 节点命名来自 `builder_naming.json`。
- **Alpha Is Luminance**：`alpha_is_luminance` 控制目标渲染器转换及全部 SG 接线成功后是否扫描目标材质连接、递归追踪上游并开启源纹理节点的 `alphaIsLuminance`。`opacity` 通道豁免；`false` 时在扫描前记 DEBUG 并跳过，不计入 `issues`。从声明了 `metallic_model` 的源材质跨渲染器转出时也会跳过该修正，以避免修改共享源 `file` 节点。
- **外来节点提示**：跨渲染器转换时，上游历史中出现属于其他渲染器的 `native_patterns` 节点，会记录非关键 WARN issue（提示在目标渲染器可能无法求值），不改写网络；置换纹理上游出现同样节点时记 WARN 并跳过转移。上游检查失败也会记为 issue。
- **插件不进入注册表**：材质插件在 `material.plugin`，CC 插件在 CC 文件的 `plugin`；一个原生分组可同时包含不同插件的节点类型。
- **缺少注册表**：文件缺失、语法错误、结构错误或重复键都会拒绝整套注册表并记录 ERROR；修正后重新加载工具。

---

<a id="common-attributes"></a>
## 3. 通用属性

`config/material/common.json` 定义属性转换中间格式的通用属性名空间以及颜色-权重配对（示例见 [`config/material/common.json`](../../config/material/common.json)）。

### 结构

```json
{
  "color_weight_pairs": [
    ["baseColor", "baseColorWeight"],
    ["specularColor", "specularWeight"]
  ],
  "base": {
    "baseColor": "baseColor",
    "baseColorWeight": "baseColorWeight",
    "metallic": "metallic",
    "roughness": "roughness"
  },
  "specular": {
    "specularWeight": "specularWeight",
    "specularColor": "specularColor",
    "specularRoughness": "specularRoughness",
    "specularAnisotropy": "specularAnisotropy",
    "ior": "ior"
  }
}
```

- `color_weight_pairs`：可选数组，默认 `[]`；每项为 `[颜色通用属性, 权重通用属性]` 两元素数组。用于黑色颜色自动归零、Builder 颜色通道自动开启权重、`fold_weight` 权重折叠。新增颜色属性时必须同步维护。
- 其余键名为分组名，值必须是对象；**键名**即允许的通用属性名。加载器和转换循环只读取这些键名，分组对象里的字符串值不参与消费。分组名与通用属性名是校验、`fold_weight` 和 `limitations` 的引用基础。

### 内置通用属性

| 分组 | 通用属性 |
|---|---|
| `base` | `baseColor`、`baseColorWeight`、`metallic`、`roughness` |
| `specular` | `specularWeight`、`specularColor`、`specularRoughness`、`specularAnisotropy`、`ior` |
| `transmission` | `transmissionWeight`、`transmissionColor` |
| `geometry` | `normal_bump`、`opacity`、`thinWalled` |
| `subsurface` | `subsurfaceWeight`、`subsurfaceColor`、`subsurfaceRadius`、`subsurfaceScale` |
| `coat` | `coatWeight`、`coatColor`、`coatRoughness`、`coatIor` |
| `fuzz` | `fuzzWeight`、`fuzzColor`、`fuzzRoughness` |
| `emission` | `emissionWeight`、`emissionColor` |
| `displacement` | `displacementScale`、`displacementTexture`（由专用置换模块处理） |

### 规则

- **主属性传递循环**遍历 `common.json` 中声明的全部通用属性，并按 `material.invert` 对需要反转的通道执行 `1 - x` 反转。`normal_bump`、`displacementScale`、`displacementTexture` 永远被主循环跳过，分别由凹凸/法线模块和置换模块处理。
- **颜色-权重配对**：当源颜色常量恰为 `(0, 0, 0)` 且配对权重为常量正数、二者均未连接时，转换采集阶段把权重视为 `0`（不修改源场景）。Builder 构建颜色通道时把目标材质的对应权重属性设为 `1`（若已映射且存在）。
- **权重折叠**：若源与目标材质对某个颜色-权重对的 `fold_weight` 状态不同，转换执行折叠或展开，见[材质配置](#material-config)。
- **映射一致性**：材质 JSON 属性段的键必须使用此处声明的通用属性名且大小写完全一致。离线交叉校验对未声明的非空映射键报 **WARN**（不是 ERROR），但转换循环只遍历已声明通用属性，多出的键不会被传递。空字符串 `""` 表示不支持该属性。
- **扩展边界**：新增通用属性需要更新 `common.json`、材质映射、`color_weight_pairs`（若为颜色-权重对）、色彩空间角色及测试；Builder 仅实现固定通道策略，新增 Builder 普通属性仍需扩展 Python 代码。

---

<a id="material-config"></a>
## 4. 材质配置

### 文件位置与命名

<a id="material-file"></a>

- 文件位于 `config/material/`，命名建议与 Maya 节点类型一致，但不强制；程序以 `material.node_type` 为主键。
- 保留文件名 `common.json` 会被加载器跳过，不当作材质。
- 同类 `node_type` 在目录中重复时，离线校验报 ERROR；加载器按文件名排序加载，保留第一个并对其余记录 ERROR。
- 材质类型自动出现在 Material Builder / Batch Builder 下拉框，无需额外注册。

### `material` 元数据块

<a id="material-metadata"></a>

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `node_type` | string | 是 | 无 | 非空 Maya 节点类型名，必须与实际类型大小写完全一致；也是材质识别、目标选择和 UI 的主键 |
| `renderer` | string | 是 | 无 | 非空字符串；必须已在 `renderers.json` 注册且不能是 `native: true` 分组 |
| `uiPanel_display_name` | string | 是 | 无 | 非空 UI 下拉框显示名 |
| `plugin` | string | 否 | `""` | 渲染器插件模块名；Builder 构建前会尝试加载，Config Validation 用它判断整组是否 SKIP |
| `short_name` | string | 否 | `""` | 材质级转换后名称后缀，目标材质节点名为 `{源材质}_{short_name}`；空时使用 `"converted"` |
| `output` | string | 否 | `"outColor"` | 材质输出属性名；用于枚举 SG 与提交接线，Builder 连接 SG 表面插槽；空字符串回退 `"outColor"` |
| `prerequisites` | object | 否 | `{}` | 材质级前置条件，`{说明键: {"attribute": "...", "value": ...}}`；每次向该材质转换或 Builder 构建时执行 |
| `builder_prerequisites` | object | 否 | `{}` | **仅 Builder 路径**的逐通道前置开关，`{通用属性名: {"attribute": "...", "value": ...}}` |
| `invert` | object | 否 | `{}` | 源属性反转声明，见下文 |
| `fold_weight` | array of string | 否 | `[]` | 声明该材质把哪些颜色属性视为已与权重合并（权重不单独存在），见下文 |
| `emission_scale` | 正数或 object | 否 | `1` | 原生自发光除数 `D` 声明；省略为固定 `1`，支持固定正数、读取场景数值和布尔开关二选一，见下文 |
| `emission_weight_connection_warning` | 非空字符串 | 否 | 无 | 目标 `emissionWeight` 接线成功后记录 WARN 和 `issues`，保留连接。仅 `RedshiftMaterial` 声明：渲染时可能忽略着色器驱动。 |
| `limitations` | array of object | 否 | `[]` | 通道限制声明，用于已知映射差异的显式提示，见下文 |
| `metallic_model` | object | 否 | 无 | 联合金属模型，见[联合金属模型](#metallic-model) |

表外字段不会被消费，不要添加没有读取方的键。

### 属性映射段

<a id="material-sections"></a>

`material` 块之外的每个顶层对象都是属性映射段，惯例分段名与通用属性分组一致：`base`、`specular`、`transmission`、`geometry`、`subsurface`、`coat`、`fuzz`、`emission`；`displacement` 是专用配置块。属性映射段中：

| 写法 | 类型 | 含义 |
|---|---|---|
| `"通用属性名": "Maya属性名"` | string | 把该通用属性映射到材质节点上的原生属性 |
| `"通用属性名": ""` | string | 显式不支持该属性；转换时跳过，Config Validation 记 SKIP |
| 省略该键或整段 | — | 等效于不支持/无映射 |
| 非字符串值 | 其他 | 离线校验报 ERROR；加载器不把它当作属性映射 |

段内以下键是段配置而不是通用属性映射，加载器不会把它们写入属性表：`node_type`、`file_source`、`lyr_src`、`output`、`prerequisites`；`displacement` 段还允许 `vector_inputs` 数组。

### 前置条件

<a id="material-prerequisites"></a>

前置条件格式为 `{ "说明键": { "attribute": "原生属性名", "value": 值 } }`；`value` 可为标量或数组（数组按多分量拆开写入）。`attribute` 为空或 `value` 为 `null` 时运行时记录 DEBUG 并跳过，不视为失败。

| 位置 | 键 | 应用路径与时机 | 失败影响 |
|---|---|---|---|
| `material.prerequisites` | 任意说明键 | 转换创建目标材质后、传输前；Builder 创建材质节点后 | 转换为关键失败并中止该材质；Builder 构建失败并中止，错误记入日志与构建结果 |
| 属性段中的 `prerequisites` | 通用属性名 | 仅转换路径，在传输该通用属性且源/目标均有非空映射时应用 | 关键失败，中止该材质 |
| `material.builder_prerequisites` | 通用属性名 | 仅 Builder 路径，在构建对应颜色/标量/联合金属度通道时应用 | 非关键，记 WARN 与构建 `issues`，继续构建 |

### `invert`：源属性反转

<a id="material-invert"></a>

某些源渲染器用 glossiness（与 roughness 相反）存储粗糙度，并由开关属性决定当前语义。`material.invert` 在转换前把指定通用属性的源值按 `1 - x` 反转。以下片段位于 `config/material/<NodeType>.json` 顶层对象的 `material` 与属性映射段内（仅展示相关部分）：

```json
{
  "material": {
    "invert": {
      "specularRoughness": { "attribute": "useRoughness", "value": 0 },
      "coatRoughness": { "attribute": "useRoughness", "value": 0 }
    }
  },
  "specular": {
    "specularRoughness": "reflectionGlossiness"
  },
  "coat": {
    "coatRoughness": "coatGlossiness"
  }
}
```

| 规格 | 类型 | 含义 |
|---|---|---|
| `true` | boolean | 恒定反转该通用属性 |
| `{ "attribute": string, "value": scalar/array }` | object | 仅当源材质 `attribute` 的当前值等于 `value` 时反转；比较为直接相等 |
| 其他/缺失键 | — | 无效声明记 WARN 并忽略该通道的反转 |

- 仅对在源材质属性表中有非空映射的通用属性生效；未映射的声明记 DEBUG 并忽略。
- 开关属性读取失败时记 WARN，并按保守假设（反转）处理。
- 常量数值直接计算 `1 - x`。
- V-Ray 的 `useRoughness=0` 时，反射、涂层和 Sheen 的 Glossiness 常量按 `1 - x` 换算，有连接时在目标插槽前各接一个 `reverse`。`useRoughness=1` 时直传，漫反射粗糙度不反转。反转作用于贴图、Ramp 或 CC 传递后的最终标量，使用 `inputX` 和 `outputX`，不修改 `file.invert`。创建或接线失败记录 WARN 和 `issues`。

### `fold_weight`：权重折叠声明

<a id="material-fold-weight"></a>

用于声明某材质把颜色与其配对权重合并存储在颜色属性中（没有独立权重属性）。每项为通用颜色属性名：

- 必须能在 `common.json` 的 `color_weight_pairs` 中找到唯一的配对权重属性；颜色与权重都必须是已声明通用属性。
- 该材质必须直接映射该颜色属性（非空），且配对权重属性不得有非空映射；同一权重不能重复折叠。
- 仅把权重映射留空不会启用折叠，必须显式声明 `fold_weight` 才会触发权重转换规则。

| 源材质表示 | 目标材质表示 | 转换行为 |
|---|---|---|
| 颜色与权重分开 | 折叠 | 计算并传递颜色 × 权重；常量直接相乘，零权重输出黑色；不创建 `multiplyDivide` 或任何辅助节点。颜色有连接且有效权重（自发光含 `emission_scale` 倍率）等于 1 时原样直通；其他情况保留可用颜色并记 WARN issue，说明未折叠的权重、倍率或丢失的动态驱动 |
| 折叠 | 颜色与权重分开 | 颜色正常传递；目标权重按源颜色信息推导：缺少颜色数据或静态纯黑为 `0`，连接或常量非黑为 `1`；自发光通道同时应用 `emission_scale` 倍率（见[转换参考](CONVERSION_zh.md#emission)） |
| 两端相同 | 同源 | 按普通映射直接传递；自发光倍率仍按 `D_target / D_source` 应用一次 |

### `emission_scale`：自发光除数声明

<a id="material-emission-scale"></a>

`material.emission_scale` 声明产生一个单位线性发光强度所需的目标原生自发光除数 `D`。令独立权重材质的有效发光为 `E = C × W / D`，折叠材质（`fold_weight`）为 `E = C / D`；转换倍率 `f = D_target / D_source`，只应用一次。渲染器专属节点、属性名和数值全部留在材质 JSON，Python 中不硬编码渲染器名或除数。省略该字段等效于固定 `1`。

| 写法 | 必填字段 | 说明 |
|---|---|---|
| 正数 | — | 固定正有限除数；省略时为 `1` |
| `{"kind": "number", ...}` | `node`、`node_type`、`attribute`、`default` | 直接读取数值属性（`float`/`double`/`long`/`short`/`byte`）；`default` 为设置节点不存在时的已验证默认除数 |
| `{"kind": "switch", ...}` | 上述字段加 `when_true`、`when_false` | 读取布尔属性并选择两个正除数之一；`default` 必须等于 `when_true` 或 `when_false`，仅在节点不存在时使用 |

离线结构校验拒绝非有限值、零或负除数、布尔/字符串、缺失 `node`/`node_type`/`attribute`/`default`、不完整开关映射（缺 `when_true`、`when_false` 或 `default`）、`default` 不属于开关两个除数、未知字段。`ConfigValidator` 通过 `attributeQuery(attribute, type=node_type, ...)` 校验节点类型上属性存在且类型匹配（数值或布尔），不要求场景中已创建设置节点。

当前内置声明：

| 材质 | 声明 | 场景读取与已验证默认值 |
|---|---|---|
| `aiOpenPBRSurface` | `kind: "number"` | `defaultArnoldRenderOptions.nitsPerUnit`（`aiOptions`）；节点缺失时默认 `1000` |
| `RedshiftOpenPBRMaterial` | `kind: "switch"` | `redshiftOptions.enableUnits`（`RedshiftOptions`）；关闭 `1000`、开启 `683`；节点缺失时默认 `683` |
| 其余材质 | 省略 | 固定 `1` |

转换按需读取源、目标的当前场景值；设置节点未创建时使用已验证默认值并记录来源；节点存在但查询/读取失败、属性缺失或值非法时，跳过该材质不可靠的发光写入，记录 WARN 和 `issues`，避免错误直通。转换不主动初始化渲染器设置节点，也不切换全局单位。每个批次共享一次设置快照（同一设置只读取一次），独立转换重新读取，批次结束或异常时清理；详见[转换参考](CONVERSION_zh.md#emission)。

### `limitations`：限制声明

<a id="material-limitations"></a>

用于让已知的映射差异在转换结果中成为可读的 WARN issue，并避免对已在声明中覆盖的属性重复报告"no target mapping"。以下片段位于 `config/material/<NodeType>.json` 顶层对象的 `material` 与 `subsurface` 段内（只映射 `active_when` 所需的 `subsurfaceWeight`，所列受限属性保持未映射）：

```json
{
  "material": {
    "limitations": [
      {
        "channel": "subsurface",
        "attributes": ["subsurfaceRadius", "subsurfaceScale"],
        "active_when": "subsurfaceWeight",
        "message": "Limited subsurface support. Review scattering settings."
      }
    ]
  },
  "subsurface": {
    "subsurfaceWeight": "subsurfaceWeight"
  }
}
```

| 字段 | 类型 | 必填 | 规则 |
|---|---|---|---|
| `channel` | string | 是 | 必须是 `common.json` 中的分组名；同一材质每个通道最多一条限制 |
| `attributes` | array of string | 是 | 非空、不重复；每项必须属于该通道分组，且在当前材质中未映射（包括未被 `fold_weight` 折叠） |
| `active_when` | string | 是 | 必须是当前材质有非空映射的通用属性，用作"该限制是否生效"的控制值 |
| `message` | string | 是 | 非空说明文字，附加到日志与 issue |

当前转换比较源与目标映射：仅当某一侧缺少列表中的属性而另一侧有映射时，才生成限制提示。`active_when` 对应源属性有连接、值非零，或受限属性之一在源上有连接时视为启用，记 WARN 并进入 `issues`；关闭时记 INFO，批处理中每条提示只记一次。提示文本包含转换方向、通道、缺失属性和 `message`。

### 完整模板

<a id="material-template"></a>

```json
{
  "material": {
    "node_type": "<MayaNodeType>",
    "plugin": "<pluginModule>",
    "short_name": "<nameSuffix>",
    "uiPanel_display_name": "<Display Name>",
    "renderer": "<registeredRendererId>",
    "output": "outColor",
    "prerequisites": {
      "<label>": { "attribute": "<mayaAttr>", "value": 1 }
    },
    "builder_prerequisites": {
      "<commonAttr>": { "attribute": "<mayaAttr>", "value": 1 }
    },
    "invert": {
      "<commonAttr>": { "attribute": "<toggleAttr>", "value": 0 }
    },
    "fold_weight": ["<commonColorAttr>"],
    "emission_scale": { "kind": "number", "node": "<settingsNode>", "node_type": "<settingsNodeType>", "attribute": "<divisorAttr>", "default": 1 },
    "limitations": [
      {
        "channel": "<group>",
        "attributes": ["<commonAttr>"],
        "active_when": "<mappedCommonAttr>",
        "message": "<review note>"
      }
    ]
  },
  "base": {
    "baseColor": "<attr or empty string>",
    "baseColorWeight": "<attr>",
    "metallic": "<attr>",
    "roughness": "<attr>"
  },
  "specular": {
    "specularWeight": "<attr>",
    "specularColor": "<attr>",
    "specularRoughness": "<attr>",
    "specularAnisotropy": "<attr>",
    "ior": "<attr>"
  },
  "transmission": {
    "transmissionWeight": "<attr>",
    "transmissionColor": "<attr>"
  },
  "geometry": {
    "normal_bump": "<bump/normal input attr>",
    "opacity": "<attr>",
    "thinWalled": "<attr>"
  },
  "subsurface": {
    "subsurfaceWeight": "<attr>",
    "subsurfaceColor": "<attr>",
    "subsurfaceRadius": "<attr>",
    "subsurfaceScale": "<attr>",
    "prerequisites": {
      "<commonAttr>": { "attribute": "<toggleAttr>", "value": 1 }
    }
  },
  "coat": {
    "coatWeight": "<attr>",
    "coatColor": "<attr>",
    "coatRoughness": "<attr>",
    "coatIor": "<attr>"
  },
  "fuzz": {
    "fuzzWeight": "<attr>",
    "fuzzColor": "<attr>",
    "fuzzRoughness": "<attr>"
  },
  "emission": {
    "emissionWeight": "<attr>",
    "emissionColor": "<attr>"
  },
  "displacement": {
    "node_type": "<displacementNodeType>",
    "displacementScale": "<attr>",
    "displacementTexture": "<input attr>",
    "file_source": "outAlpha",
    "lyr_src": "outAlpha",
    "output": "<output attr>"
  }
}
```

---

<a id="metallic-model"></a>
## 5. 联合金属模型

`material.metallic_model` 让没有直接金属度输入（或使用不同金属度工作流）的材质用配置参数描述其金属度近似模型。源或目标任一端声明该字段时，`metallic` 不再走普通属性传递，而是与 `baseColor`、`baseColorWeight` 一起进入联合近似路径；所有渲染器使用同一机制。以下片段位于 `config/material/<NodeType>.json` 顶层对象内（`baseColor` 与 `baseColorWeight` 必须映射，且不直接映射 `metallic`）：

### 字段

```json
{
  "material": {
    "metallic_model": {
      "mode_attr": "fresnelMode",
      "mode_value": 0,
      "model_attr": "modelType",
      "model_value": 1,
      "energy_attr": "energyComp",
      "energy_value": 1,
      "face": "specularFaceAttr",
      "edge": "specularEdgeAttr",
      "exponent": "fresnelShapeAttr",
      "f0": 0.04,
      "dielectric_power": 4.2,
      "metal_power": 3.15,
      "mixed_power": 4.5,
      "split": 0.8
    }
  },
  "base": {
    "baseColor": "baseColor",
    "baseColorWeight": "baseWeight"
  }
}
```

| 字段 | 类型 | 必填 | 约束与默认值 | 含义 |
|---|---|---|---|---|
| `mode_attr` | string | 是 | 合法简单标识符；六个属性名互不重复 | 原生模式开关属性 |
| `model_attr` | string | 是 | 合法简单标识符；互不重复 | 原生模型选择属性 |
| `energy_attr` | string | 是 | 合法简单标识符；互不重复 | 原生能量补偿属性 |
| `face` | string | 是 | 合法简单标识符；互不重复 | 正面反射输入属性 |
| `edge` | string | 是 | 合法简单标识符；互不重复 | 边缘反射输入属性（模型要求写入白色常量） |
| `exponent` | string | 是 | 合法简单标识符；互不重复 | 反射指数属性 |
| `mode_value` | integer | 是 | 必须为整数 | 写入 `mode_attr` 的模式值 |
| `model_value` | integer | 是 | 必须为整数 | 写入 `model_attr` 的模型值 |
| `energy_value` | number | 是 | 有限数 | 写入 `energy_attr` 的值 |
| `f0` | number | 是 | 有限数，范围 `[0, 1]` | 介电反射率 |
| `split` | number | 是 | 有限数，范围 `[0, 1]` | 贴图均值选择指数的分界 |
| `dielectric_power` | number | 是 | 有限数，`> 0` | 介电端指数 |
| `metal_power` | number | 是 | 有限数，`> 0`，且不得等于 `dielectric_power` | 金属端指数 |
| `mixed_power` | number | 是 | 有限数，`> 0` | 低金属度贴图均值时使用的混合指数 |

未知字段报 ERROR。声明 `metallic_model` 时还必须满足映射约束：`baseColor` 与 `baseColorWeight` 都有非空映射，且不直接映射 `metallic`（不存在或其映射为空字符串）。不满足时离线校验报 ERROR，加载器也会跳过该材质并记录 ERROR。

### 语义

- **作为目标**：写入模型常量（模式、模型、能量、白色边缘），把 `baseColor` 写入漫反射颜色，目标 `baseColorWeight` 写入 `B × (1 - m)`，`face` 写入 `f0 × (1 - m) + C × m`，`exponent` 写入 `dielectric_power + (metal_power - dielectric_power) × m`。`m` 夹在 `[0, 1]`。只写目标材质属性，不创建辅助、算术或补偿节点，不修改源 `file` 节点与共享上游属性；每次近似、回退或精度损失都记 WARN issue。
- **常量与贴图输入**：常量 `metallic` 直接按公式近似。金属度贴图只在满足静态、非交错 1/8 位灰度或 8 位 RGB PNG、单文件与解码扫描行不超过 64 MiB、像素总数不超过 4096×4096 等条件下读取统计均值；sRGB 先线性化后求均值，不做色域转换。仅当金属度插槽是已验证的 Raw 单通道灰度 `file.outColorR` 且 `baseColorWeight` 为常量 1 时，才使用反转透明度路径；其他情况以均值常量公式回退并上报。修改贴图后需重新转换以刷新统计。统计缓存仅属于单次批次/转换操作。
- **作为源（反向推断）**：读取源材质的原生开关、边缘色、指数、正面反射、基色与权重控制。要求模式/模型/能量为与配置相符的常量、边缘色为常量白色，否则记 WARN 并拒绝推断；指数必须落在两指数端点范围内，再通过面颜色公式、基色、漫反射增益和贴图均值交叉校验恢复 `m` 与权重。推断被拒绝或存在歧义时不猜测金属度值，仅上报 WARN issue；`m = 1` 时权重因漫反射增益为零不可观测，按 1 还原并告警。
- **联合路径附加提示**：非中性的 `opacity`、`transmissionWeight`、`coatWeight` 会提示与目标模型不等价；`baseColorWeight` 或 `metallic` 上游存在 CC 时不进行近似并上报。
- **Builder**：材质声明 `metallic_model` 时，Builder 构建 `baseColor` 与 `metallic` 纹理并交给同一模型；缺少 `metallic` 输入时默认 `m = 0`；金属度纹理用 `file.outColorR` 驱动模型；被模型消费的通道不再走普通直接映射，未消费的金属度纹理记构建 issue。模型未提供独立 `baseColorWeight` 输入时按常量权重 1 处理。

---

<a id="bump-normal"></a>
## 6. 凹凸与法线配置

`config/bumpNormal.json` 由顶层 `common` 默认值对象与按渲染器 ID 分组的 `bump` / `normal` 段组成（示例见 [`config/bumpNormal.json`](../../config/bumpNormal.json)）。源端按节点类型识别，目标端按 `renderer` 查找。

### 统一字段

<a id="bump-normal-fields"></a>

```json
{
  "common": {
    "bump": { "scale": "scale", "file_source": "outAlpha", "default_scale": 0.1 },
    "normal": { "scale": "scale", "file_source": "outColor", "default_scale": 1.0 }
  },
  "example": {
    "bump": {
      "is_material_attribute": false,
      "node_type": "ExampleBump",
      "input": "bumpInput",
      "output": "bumpOutput",
      "scale": "bumpScale",
      "is_normal": "mode",
      "is_normal_value": 0,
      "file_source": "outColor",
      "default_scale": 0.1
    },
    "normal": {
      "is_material_attribute": false,
      "node_type": "ExampleBump",
      "input": "bumpInput",
      "output": "bumpOutput",
      "scale": "bumpScale",
      "is_normal": "mode",
      "is_normal_value": [1, 2],
      "normal_space": { "tangent": 1, "object": 2 },
      "file_source": "outColor",
      "default_scale": 1.0
    }
  }
}
```

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `is_material_attribute` | boolean | 否 | `false` | `false`：独立节点模式，创建专用凹凸/法线节点；`true`：材质内嵌模式，不创建独立节点，直接写目标材质属性 |
| `node_type` | string | 条件必填 | `""` | 独立节点模式的节点类型；`is_material_attribute: false` 时必填；内嵌模式不使用 |
| `input` | string | 条件必填 | `""` | 接收上游纹理的输入属性；独立节点模式必填；内嵌模式为材质上的输入属性名 |
| `output` | string | 条件必填 | `""` | 连向材质 `normal_bump` 映射属性的输出属性；独立节点模式必填；内嵌模式不使用 |
| `scale` | string | 否 | `""` | 强度属性；转换复制源强度，Builder 写入 `default_scale` |
| `is_normal` | string | 否 | `""` | 模式开关属性；与 `is_normal_value` 必须成对出现，只声明其中之一报 ERROR |
| `is_normal_value` | scalar 或非空 scalar 数组 | 条件必填 | 无 | normal 模式的开关取值；数组表示多个取值都代表 normal，写入时优先取数组第一个元素；不得为空数组 |
| `normal_space` | object | 否 | `{}` | 若声明必须为非空对象，`{空间名: 开关值}` 且值必须属于该段 `is_normal_value` 的取值集合；声明表示目标能把法线空间切到这些空间；未声明表示只有切线空间。通常需要同时存在 `is_normal` / `is_normal_value` |
| `file_source` | string | 否 | `"outColor"` | 贴图节点（Builder 为 `file`）用于连接的输出属性；`common` 中常为 bump 设 `outAlpha`、normal 设 `outColor` |
| `default_scale` | number | 否 | 无（`common` 可提供） | Builder 创建节点时写入 `scale` 的默认强度；省略时 Builder 不写入该属性。转换不使用此字段 |
| `path` | string | 否 | `""` | 内嵌贴图路径属性（节点自身保存路径、没有上游连接）；非空表示按内嵌路径节点处理 |
| `extra_nodes` | array of object | 否（仅 `normal` 段） | `[]` | 共享 normal 模式的额外节点类型列表 |

### `normal.extra_nodes[]`

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `node_type` | string | 是 | 无 | 额外节点类型名，非空 |
| `path` | string | 是 | 无 | 节点内嵌贴图路径属性名，非空 |
| `output` | string | 否 | `""` | 节点输出属性名 |
| `scale` | string | 否 | `""` | 强度属性名 |
| `file_source` | string | 否 | 继承所属 `normal` 段的 `file_source` | 补建 `file` 节点后使用的输出属性 |

`extra_nodes` 声明与 normal 共享模式但把贴图路径内嵌在属性中的源节点类型。读取到非空 `path` 时转换补建 `file` 节点（复用已有 `place2dTexture` 或新建 `p2d_{节点名}`，`file` 命名 `tex_{节点名}`）并走通用法线链路；不搬运 `repeats`/`wrap`/`uvSet`/`flipY` 等 UV 或节点属性，也不设置色彩空间；空 `path` 按跳过处理。`file` 创建、写路径或 `place2dTexture` 连接等关键物化失败记 ERROR 并使整个材质转换失败；已创建节点保留在场景。`extra_nodes` 目前用于源识别与转换，Builder 只使用 `bump` / `normal` 主段。

### 三种节点模式

<a id="bump-normal-modes"></a>

| 模式 | 判别方式 | 配置特征 |
|---|---|---|
| 独立节点、不同类型 | 节点类型直接区分 bump 与 normal | `bump.node_type` 与 `normal.node_type` 不同，均 `is_material_attribute: false` |
| 共享节点类型 | 同一个节点类型靠开关属性取值区分 | `bump.node_type == normal.node_type`，两段都声明 `is_normal`，bump 值为 0 类取值，normal 值为包含 bump 之外取值的标量或数组 |
| 材质内嵌属性 | 不创建专用节点，直接读写材质属性 | `is_material_attribute: true`，`input` / `scale` 指向材质属性，normal 模式通过材质属性开关切换 |

补充规则：

- `common` 段只保存可按段缺省合并的字段（仅对渲染器段中缺少的键生效，不做深层合并）；推荐渲染器段写全字段，不依赖兜底。`common` 本身不作为渲染器条目校验。
- 未注册的渲染器段报 ERROR；非原生渲染器缺少同 `renderer` 的材质配置时报 ERROR；原生分组允许只有 `bumpNormal.json` 段而无材质配置。
- 读取源凹凸/法线时会按实际节点类型在所有渲染器配置中查找匹配（包括 `extra_nodes`），不限于源材质自己的渲染器；共享类型节点再用开关值判定 bump/normal 及空间。没有空间开关的映射视为切线空间。
- 目标不支持源 `object` 法线空间时，写入目标可用模式并记录 WARN issue，不静默降级。
- 跨渲染器转换创建独立凹凸/法线节点时命名为 `{源节点}_{renderer_short_name}{Bump|Nrm}`；同渲染器转换直接复用既有节点。
- Builder 的 `normal_bump` 输入通道默认按 normal 模式构建，可由扫描/调用方 `channel_options` 指定 bump（纹理通道 `type: "bump"` 会生成该选项）；目标材质必须有 `normal_bump` 映射，目标渲染器必须有对应段。Builder 只写切线模式，使用 `default_scale` 和 `file_source`，没有 `extra_nodes` 输出路径。

---

<a id="displacement-config"></a>
## 7. 置换配置

置换配置是材质 JSON 顶层的 `displacement` 对象；目标配置同时决定该材质是否支持置换以及 Builder 如何连接置换链。以下片段位于 `config/material/<NodeType>.json` 顶层对象的 `displacement` 键下（仅展示置换配置块）：

### 字段

<a id="displacement-fields"></a>

```json
{
  "displacement": {
    "node_type": "ExampleDisplacement",
    "vector_inputs": ["vectorDisp"],
    "displacementScale": "scale",
    "displacementTexture": "texMap",
    "file_source": "outAlpha",
    "lyr_src": "outColor",
    "output": "out"
  }
}
```

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `node_type` | string | 否 | `""` | 目标置换节点类型名；`"displacementShader"` 是内置原生置换节点类型标识；为空表示不支持目标置换节点 |
| `displacementScale` | string | 否 | `""` | 置换节点上接收强度的属性 |
| `displacementTexture` | string | 否 | `""` | 置换节点上接收纹理的输入属性；转换与 Builder 要求 `node_type` 与该字段均非空才视为配置了目标置换 |
| `file_source` | string | 否 | `"outAlpha"` | `file` 节点用于连接置换输入的输出属性；灰度图通常取 `outAlpha` |
| `lyr_src` | string | 否 | `"outAlpha"` | Builder 完整链中 `layeredTexture` 输出到置换节点的属性；输入接收颜色时通常用 `outColor` |
| `output` | string | 否 | `"displacement"` | 置换节点连向 SG 置换插槽的输出属性；转换优先尝试此属性，再回退 `outDisplacement`、`out`、`outColor` |
| `vector_inputs` | array of string | 否 | `[]` | 必须是唯一、合法简单标识符；列出源置换节点上的向量输入属性，用于检测不可转换的向量置换 |

### 行为与规则

- **转换方向**：转换只在不同渲染器之间执行置换转换；同渲染器不处理置换。源置换从每个 SG 的源渲染器置换插槽（`displacement_slot`，缺失回退标准插槽）读取；没有连接时还会按源材质的 `displacementTexture` 同名属性探测直接置换输入。
- **原生节点类型**：`node_type: "displacementShader"` 与源侧同为 `displacementShader` 时，若源/目标插槽一致则不创建节点（no-op）；若源置换仍留在与目标不同的专用插槽上，记 WARN issue 并保持源置换不动。只有一侧使用 `displacementShader`，或配置其他节点类型时，转换会通过 `shadingNode(asUtility=True)` 创建目标置换节点并把纹理、强度与输出接入；Builder 始终按 `node_type` 通过 `shadingNode(asShader=True)` 创建节点（包括 `displacementShader`）。Config Validation 对 `displacementShader` 记 INFO 但仍创建临时节点核对属性。
- **目标缺少置换配置**：目标 `node_type` 或 `displacementTexture` 为空时，若源 SG 存在有效置换，转换记 WARN issue 并跳过，不静默丢弃。
- **源读取失败与向量置换**：源置换插槽查询失败或纹理输入读取失败为关键失败；源置换节点没有纹理输入时跳过；`vector_inputs` 中有连接或非零向量值时记 WARN issue（只支持标量置换），读取向量属性失败为关键失败。
- **跨渲染器外来上游节点**：目标渲染器的外来 `native_patterns` 若出现在置换纹理上游历史中，记 WARN issue 并跳过该 SG 的置换转移；历史检查失败为关键失败。
- **节点复用与命名**：目标置换节点命名为 `{源材质}_{renderer_short_name}Disp`。多个 SG 共享相同源纹理插槽与强度时复用同一个目标置换节点。
- **插槽与事务**：目标 SG 置换插槽已连接无关节点时，在任何 SG 改接前关键失败（拒绝覆盖未知网络）。置换准备阶段只创建并校验节点，不修改 SG；提交阶段与表面插槽在同一 SG 事务中提交，失败只回滚实际改动的 `(sg, slot)` 对。旧置换节点不删除，仅在新连接提交后断开不同源插槽上的被转换源置换链接。
- **Builder 路径**：目标 `node_type` 与 `displacementTexture` 任一为空或目标 `normal_bump` 等映射缺失时记构建 issue 并跳过对应通道；完整链（`use_full_chain`）创建 2 层 `layeredTexture`，把 `file_source` 分别连到 `inputs[1].colorR/G/B`，再以 `lyr_src` 连到置换节点 `displacementTexture`；直接模式用 `smart_connect` 连接 `file_source` 与置换输入；置换节点 `output` 连接到 SG 的置换插槽（从注册表解析，必要时回退标准插槽）。

---

<a id="cc-node-config"></a>
## 8. 颜色校正（Color Correction）配置

颜色校正配置位于 `config/colorCorrection/`：`common.json` 声明通用参数契约，每个 `<node_type>.json` 声明一个 Maya CC 节点的输入/输出、模式开关、参数编解码、算法与守卫。节点文件名必须严格等于 `<node_type>.json`，目录中没有版本字段或其他旧格式兼容。

### 转换模型与索引

- **源识别**：按 Maya 节点类型在 `cc_by_node_type` 中查找配置（包含 `default_target: false` 的非默认源节点）；识别会遍历上游历史与输入连接。
- **目标选择**：按目标 `renderer` 在 `cc_target_by_renderer` 中选择唯一 `default_target: true` 的节点配置；转换与 Builder 都使用该默认目标。每个渲染器恰好一个 `default_target: true`。
- **同渲染器**：保留现有 CC 链，不替换、不改写。
- **跨渲染器**：上游任意深度 CC（直连、经中间节点、串联 CC）都原地替换为目标渲染器默认 CC。目标 CC 接管源输入（有连接转移连接，无连接读取常量 RGB 经回读验证复制）并重定向源 CC 的全部下游信号插槽（含主输出、`outAlpha` 与分量角色、未选中但共享该 CC 的材质）。中间节点保留原位；旧 CC 与旧节点不删除；不插入补偿或辅助节点。该操作会改写原网络并影响共享该 CC 的其他材质，转换前应保存场景。
- **批次与回滚**：同一批次共享的源 CC 只转换一次并复用；每个材质有独立 CC 边事务，材质失败会回滚本次改写的 CC 连接并上报无法恢复的项；整批转换是一个 Undo 步骤。
- **输出角色**：`output` 是主 RGB 输出。可选 `output_roles` 把 `red`/`green`/`blue`/`alpha` 映射到互不重复的分量属性（且不得等于 `output`）。源侧按配置角色解析下游信号插槽；目标侧若配置了非空 `output_roles`，缺少源侧需要的角色会在创建/改写目标 CC 前关键失败（`output_role_missing`），不会猜测或替代输出。未声明或空的 `output_roles` 保持旧行为：目标沿用同名输出属性。
- **输入遮罩**：可选 `input_mask` 指定标量遮罩属性；作为源时，遮罩必须存在、无驱动、可读取且值等于 1，否则在任何目标改写前关键失败（`unsupported_mask`），不近似或丢弃遮罩。
- **CC 配置缺失/无效**：整目录校验失败或目录缺失时加载器记录 ERROR、清空所有 CC 索引与通用参数，所有 CC 节点不再被识别，上游连接按普通属性传递处理；不产生 CC 专属 issue。目标渲染器没有 CC 配置时：带上游输入的直连 CC 旁路直连上游并记 WARN `target_cc_missing`（连接失败为关键失败）；仅有常量输入的直连 CC 关键失败 `bypass_input_missing`；无法安全旁路的链保持源网络不动并上报。

### 通用参数 `common.json`

<a id="cc-common-parameters"></a>

```json
{
  "parameters": {
    "gain": { "type": "rgb", "neutral": [1.0, 1.0, 1.0], "combine": "multiply" },
    "offset": { "type": "rgb", "neutral": [0.0, 0.0, 0.0], "combine": "add" },
    "gamma": { "type": "float", "neutral": 1.0, "combine": "single" },
    "contrast": { "type": "float", "neutral": 1.0, "combine": "single" },
    "contrast_pivot": { "type": "float", "neutral": null, "combine": "single" },
    "saturation": { "type": "float", "neutral": 1.0, "combine": "single" },
    "hue": { "type": "float", "neutral": 0.0, "combine": "single" }
  }
}
```

顶层只允许 `parameters` 对象（必填）。

| 字段 | 类型 | 必填 | 规则 |
|---|---|---|---|
| `parameters.<name>` | object | 是 | 参数名非空；节点映射的 `parameter` 必须引用这里声明的名称 |
| `type` | string | 是 | `rgb` 或 `float`；决定通用值形状与可用的编码类型 |
| `neutral` | 数组/数值/`null` | 是 | `rgb` 必须是三个有限数数组；`float` 必须是有限数；仅 `contrast_pivot` 允许 `null`（无统一中性值）；缺失报 ERROR |
| `combine` | string | 是 | `rgb` 只允许 `multiply` 或 `add`；`float` 只允许 `single` |

当前内置七个通用参数为 `gain`、`offset`、`gamma`、`contrast`、`contrast_pivot`、`saturation`、`hue`。新增通用参数需要先扩展编解码、映射、校验和测试，不能仅靠新增 JSON 自动获得新算法。通用 Hue 周期固定为 360°，`common.json` 不得声明 `period` 字段。

### 节点顶层字段 `<node_type>.json`

<a id="cc-node-fields"></a>

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `node_type` | string | 是 | 无 | 非空 Maya 节点类型名，必须与文件名完全一致；整个 CC 目录不可重复 |
| `renderer` | string | 是 | 无 | 非空字符串；必须在 `renderers.json` 注册；非原生渲染器还必须有对应材质配置 |
| `plugin` | string | 是 | 无 | 非空插件模块名；Config Validation 检测插件加载，失败整组 SKIP |
| `default_target` | boolean | 是 | 无 | 是否该渲染器的默认 CC 目标；每个渲染器恰好一个 `true`；为 `true` 时 `target_modes` 至少一项 |
| `input` | string | 是 | 无 | 非空 CC 主颜色输入属性名 |
| `input_mask` | string | 否 | `""` | 若声明必须为非空字符串；标量遮罩属性名，源侧遮罩不为常量 1 时关键阻止转换 |
| `output` | string | 是 | 无 | 非空 CC 主 RGB 输出属性名 |
| `output_roles` | object | 否 | `{}` | 键只能是 `red`/`green`/`blue`/`alpha`；值必须是互不重复、且不等于 `output` 的合法简单标识符属性名；省略或空对象保持同名输出兼容行为 |
| `target_modes` | array of string | 是 | 无 | 允许写入的目标模式 id 列表，按优先级排序；不可重复，必须引用本文件已声明且非 `unsupported_reason` 的模式；`default_target: true` 时不得为空 |
| `modes` | array of object | 是 | 无 | 模式数组，至少包含目标模式；详见下文 |

### 模式 `modes[]` 与 `when`

<a id="cc-modes"></a>

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | 无 | 非空模式 id，文件内唯一 |
| `when` | array of object | 是 | 无 | 条件数组，可为 `[]` 表示无条件匹配；每项只含 `attribute`（非空开关属性名）与 `value`（布尔或有限数），二者必填 |
| `unsupported_reason` | string | 否 | 无 | 若声明必须为非空字符串；标记该模式不支持写入，不可列入 `target_modes`；源匹配到该模式时记 WARN `unsupported_mode` 并视为源模式未知，`params` 可为空数组 |
| `params` | array of object | 是 | 无 | 参数映射数组，允许为空数组 |

条件规则：

- 同一模式内同一 `attribute` 不可重复或冲突（同值重复与不同值冲突均报 ERROR）。
- 不同模式的 `when` 必须互斥：若两个模式对共有属性条件相同（或都没有可区分它们的条件）会被判为歧义并报 ERROR。单模式可无条件 `when: []`；多个模式时至少需要一个能区分它们的条件属性。
- 条件 `value` 类型必须匹配原生开关属性：Config Validation 检查布尔、枚举（索引在数量范围内）、整数和浮点类型。
- 源模式选择读取配置中出现的全部开关属性；开关缺失、受驱动或读取失败记 WARN（`switch_missing` / `switch_driven` / `switch_read_failed`），无匹配记 `no_mode_match`，多匹配记 `ambiguous_mode`；这些情况不猜测源参数，但仍继续目标 CC 创建与接线。目标模式的开关配置/选择/写入/回读验证失败为关键失败。

### 参数映射 `params[]`

<a id="cc-mappings"></a>

| 字段 | 类型 | 必填 | 默认值 | 适用条件与说明 |
|---|---|---|---|---|
| `parameter` | string | 是 | 无 | 通用参数名，必须在 `common.json` 声明 |
| `attribute` | string | 是 | 无 | 原生 Maya 属性名，非空 |
| `encoding` | string | 是 | 无 | 编码类型，决定原生 Maya 属性类型与通用参数类型；见下表 |
| `algorithm` | string | 条件必填 | 无 | 仅 `contrast` / `saturation` / `hue` 必填，其他参数禁止声明；取值见算法表 |
| `fixed_pivot` | number | 否 | 无 | 仅 `contrast` 且 `algorithm: "linear"` 可用，有限数；线性对比度必须在 `fixed_pivot` 与该模式内 `contrast_pivot` 映射中恰好声明一个（同时声明或都未声明均 ERROR） |
| `range` | array | 否 | 无 | `[min, max]` 两元素数组，端点可为 `null` 或有限数，`min <= max`；声明可编码原生值范围，编码与目标回读时检查；Config Validation 核对不超出 Maya 属性硬边界 |
| `period` | number | 条件必填 | 无 | 仅 `hue_degrees` 必填：有限数且 `> 0`，原生属性每 360° 一圈的单位数；其他编码禁止声明 |
| `center` | number | 条件必填 | 无 | 仅 `hue_degrees` 必填：有限数，中性原始值；其他编码禁止声明 |
| `writable` | boolean | 否 | `true` | `false` 表示仅检测/报告：源非中性值记 WARN 且不进入通用参数，目标侧永不写入该映射 |
| `accepts` | object | 否 | 无 | 支持值域/组合守卫，见下文 |
| `derived` | array of object | 否 | 无 | 非空派生输出数组，与主映射一起编码到目标原生属性；见下文 |
| `target_only` | boolean | 否 | `false` | `true` 时源侧完全跳过（不读取、不推理），只在目标编码时使用 |

字段集合固定：上表未列出的键（包括禁止的 `type`）一律按未知字段报 ERROR。

同一模式内同一 `parameter` 出现多条映射时，只有 `common.json` 中 `combine` 为 `multiply` 或 `add` 的参数允许（通常用于把两个源属性合成一个通用增益或偏移）；`combine: "single"` 的参数重复映射报 ERROR。

### 编码类型 `encoding`

<a id="cc-encodings"></a>

编码类型由 `core/config/cc_encoding.py` 统一登记，Schema 与加载器共用该表推导原生 Maya 类型和通用参数类型。不要写 `type`。

| `encoding` | 原生 Maya 类型 | 通用参数类型 | 解码 / 编码语义与约束 |
|---|---|---|---|
| `identity_rgb` | `float3` / `double3` | `rgb` | RGB 逐分量直接映射 |
| `broadcast_float` | `float` / `double` | `rgb` | 标量广播为 `(v, v, v)`；编码要求 RGB 三个分量一致（float32 容差） |
| `pow2_stops` | `float` / `double` | `rgb` | 曝光档数：`gain = 2 ** stops`，`stops = log2(gain)`；要求均匀 RGB 且增益 `> 0` |
| `identity_float` | `float` / `double` | `float` | 标量直接映射；Gamma 等参数要求值 `> 0` |
| `plus_one_float` | `float` / `double` | `float` | `通用值 = raw + 1`，`raw = 通用值 - 1` |
| `scale2_float` | `float` / `double` | `float` | `通用值 = raw × 2`，`raw = 通用值 / 2` |
| `hue_degrees` | `float` / `double` | `float` | 仅 `parameter: "hue"`；`度 = (raw - center) × 360 / period`；必须声明 `period` 与 `center`；编码在 `range` 内选择最接近 `center` 的周期代表值，无法表示时报 `hue_unreachable` |
| `uniform_rgb` | `float3` / `double3` | `rgb` | 原生 RGB 三分量必须一致（不一致报 `rgb_not_uniform`）；解码为 `(v, v, v)`，编码要求均匀值 |
| `uniform_rgb_float` | `float3` / `double3` | `float` | 原生 RGB 必须一致，解码为标量 `v`，编码为 `(v, v, v)`；`contrast_pivot` 必须 `> 0` |
| `power_contrast_rgb` | `float3` / `double3` | `float` | 归一化幂曲线对比度，原生为有符号对比度（夹在 `[-1, 1]` 映射为曲线尺度），要求均匀 RGB；仅用于 `contrast` 且 `algorithm: "power"` |
| `power_contrast_float` | `float` / `double` | `float` | 归一化幂曲线对比度标量；仅用于 `contrast` 且 `algorithm: "power"`，编码要求对比度 `> 0` |
| `hsv_hue_turns` | `float3` / `double3` | `float` | 仅 `parameter: "hue"`；共用 HSV 向量的色相分量（第 1 分量，单位为圈）：`度 = raw[0] × 360`，编码为 `(度/360, 1, 1)`；向量明度分量必须保持中性 `1` |
| `hsv_saturation` | `float3` / `double3` | `float` | 仅 `parameter: "saturation"`；共用 HSV 向量的饱和度分量（第 2 分量）：解码 `raw[1]`，编码为 `(0, 饱和度, 1)`；向量明度分量必须保持 `1` |

编码与参数类型必须匹配（例如 `broadcast_float` / `pow2_stops` 只用于 `rgb` 参数，`hue_degrees` / `hsv_hue_turns` 只用于 `hue`，`hsv_saturation` 只用于 `saturation`），不匹配或无编码均报 ERROR。对同一向量属性的 `hsv_hue_turns` 与 `hsv_saturation` 目标写入会合并为一个向量操作，保留各自中性分量。

### 算法 `algorithm`

<a id="cc-algorithms"></a>

| 参数 | 允许算法 | 说明 |
|---|---|---|
| `contrast` | `linear`、`power` | `linear` 需要固定或动态 pivot（见 `fixed_pivot` 规则）；`power` 必须配合专用 `power_contrast_rgb` / `power_contrast_float` 编码才属于可写精确映射，否则为近似/仅检测 |
| `saturation` | `hsv_scale`、`midpoint_scale`、`unknown` | `unknown` 仅检测/报告；`hsv_scale` / `midpoint_scale` 来自不同去饱和参考，源/目标算法族不相同不能写入 |
| `hue` | `hsv_rotation`、`unknown` | `unknown` 仅检测/报告；`hsv_rotation` 按度数与 `period`/`center`/`range` 换算 |

- 算法族（以及 `unknown`）源与目标必须一致且非 `unknown` 才可写入；不一致记 WARN `algorithm_mismatch`，目标为 `unknown` 记 `unsupported_algorithm`，跳过该参数但保留其他可表示参数与接线。
- `writable: false` 或 `algorithm: "unknown"` 归类为仅检测/报告（`not_writable` / `unsupported_algorithm`）；无专用归一化编码的旧式 `power` 归类为近似规则（`approximate_rule`），当前不写入；只有带 `power_contrast_rgb` / `power_contrast_float` 且 `algorithm: "power"`、`writable: true` 的映射视为精确可写。
- 线性对比度需要源 pivot 与目标 `fixed_pivot` 一致（`pivot_mismatch` 否则），或目标有可写 `contrast_pivot` 映射；归一化幂曲线对比度要求正 pivot 等守卫通过。参数不可写或守卫失败只记 WARN 并保留可用接线；目标模式选择优先完整覆盖所有非中性参数的 `target_modes`，否则选择可表示参数最多的模式，平手取靠前。

### `accepts` 支持范围守卫

<a id="cc-accepts"></a>

`accepts` 是非空对象，字段集合固定，至少声明 `range`、`values`、`requires` 之一：

| 字段 | 类型 | 含义 |
|---|---|---|
| `range` | `[min, max]` | 两元素数组，端点 `null` 或有限数，`min <= max`；按解码后的通用值判断，超出支持范围记 `out_of_scope` |
| `values` | 非空有限数数组 | 通用值不在允许列表内（float32 容差）记 `out_of_scope` |
| `requires` | object | `{参数名: [允许值数组]}`；参数名必须在 `common.json` 声明，允许值数组非空且均为有限数；组合不满足记 `unsupported_combination` |

- `accepts` 按**解码后的通用值**判断（不是原生原始值）；它与原生 `range`、Maya 属性硬范围相互独立。
- 源侧守卫失败：参数记 WARN 并从通用参数移除；源参数失败会向上传递到 `requires` 依赖，依赖参数按不可用处理（记 `unsupported_combination`），不会把失败参数当作中性值。明确中性值及有契约中性值但源映射未声明的参数仍可按中性值参与依赖判定；没有中性值且缺失的参数不满足依赖。`contrast` 与 `contrast_pivot` 的守卫交互：对比度为中性时不校验 pivot；对比度非中性时 pivot 守卫失败报告 `contrast_pivot` 并阻止对比度写入，对比度守卫失败会同时移除关联 pivot，不留下孤立 pivot；`fixed_pivot` 映射不要求动态 pivot 映射。
- 目标侧守卫失败：该参数记 WARN 且不写入，影响该模式的可表示参数集合；其他参数与接线继续。守卫失败原因（`range`/`values` 为 `out_of_scope`，`requires` 为 `unsupported_combination`）参与依赖与模式选择。

### `derived` 派生输出

<a id="cc-derived"></a>

`derived` 是非空数组，每项只允许 `parameter`、`attribute`、`encoding`、`range`、`value`（禁止写 `type`）：

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `attribute` | string | 是 | 目标 CC 节点上的原生属性名，非空；同一 `derived` 数组内不可重复 |
| `encoding` | string | 是 | `constant`、`power`、`shift_rgb` 或 `parameter_copy` |
| `parameter` | string | 条件必填 | 仅 `power` 与 `parameter_copy` 需要；必须是已声明通用参数，且不得出现在 `constant` / `shift_rgb` 中 |
| `value` | number | 条件必填 | 仅 `constant` 与 `shift_rgb` 需要，有限数；不得出现在 `power` / `parameter_copy` 中 |
| `range` | `[min, max]` | 否 | 同映射的 `range` 格式，对派生输出值检查，并由 Config Validation 核对原生属性硬范围 |

| `derived.encoding` | 原生类型 | 行为 |
|---|---|---|
| `constant` | `float` | 写入常量 `value` |
| `power` | `float` | 计算 `parameter 对应通用值 ** 当前映射通用值`，例如 Gamma 组合的增益补偿 |
| `shift_rgb` | `rgb` | 计算当前通用 RGB/标量各分量加 `value`（生成第二个端点）；Schema 只允许用于 `encoding: "uniform_rgb"` 且 `parameter: "offset"` 的映射 |
| `parameter_copy` | `float` | 复制另一个通用参数值写入标量属性（用于联动 pivot 等）；Schema 只允许用于 `encoding: "power_contrast_float"` 且 `parameter: "contrast"` 的映射，且规则 `parameter` 必须为 `contrast_pivot` |

- 在源侧，带 `derived` 规则的映射仍参与读取，并校验其链接的派生属性：`shift_rgb` 期望值需与源属性一致（如第二个端点等于第一个端点加 `value`），`parameter_copy` 的 pivot 属性需可读且为正；派生属性缺失、受驱动、读取失败或不一致会把该参数记为失败并记 WARN issue。
- 在目标侧，`derived` 输出与主映射一起编码并写入；使用 `target_only: true` 的映射不在源侧读取（如仅目标端使用的 Gamma 组合）。
- 同一原生目标 CC 的派生参数组写入或回读失败会先尝试恢复，无法确认恢复时记关键 `recovery_failed`，阻止 SG 提交并回滚该材质 CC 边改动。

### 最小示例

以下示例使用合成渲染器标识 `example`，实际接入时替换为已注册的渲染器与真实节点/属性名；两个模式用 `contrastMode` 的互斥取值区分。

```json
{
  "node_type": "ExampleColorCorrect",
  "renderer": "example",
  "plugin": "examplePlugin",
  "default_target": true,
  "input": "inputColor",
  "input_mask": "inputMask",
  "output": "outColor",
  "output_roles": {
    "red": "outColorR",
    "green": "outColorG",
    "blue": "outColorB",
    "alpha": "outAlpha"
  },
  "target_modes": ["default", "power"],
  "modes": [
    {
      "id": "default",
      "when": [{ "attribute": "contrastMode", "value": 0 }],
      "params": [
        { "parameter": "gain", "attribute": "level", "encoding": "broadcast_float" },
        { "parameter": "offset", "attribute": "bias", "encoding": "identity_rgb" },
        { "parameter": "gamma", "attribute": "gamma", "encoding": "identity_float", "range": [0.0, null] },
        { "parameter": "contrast", "attribute": "contrast", "encoding": "identity_float", "algorithm": "linear", "fixed_pivot": 0.5 },
        { "parameter": "hue", "attribute": "hue", "encoding": "hue_degrees", "algorithm": "hsv_rotation", "period": 360.0, "center": 0.0 },
        {
          "parameter": "saturation",
          "attribute": "saturation",
          "encoding": "identity_float",
          "algorithm": "hsv_scale",
          "accepts": { "range": [0.0, 1.0] }
        }
      ]
    },
    {
      "id": "power",
      "when": [{ "attribute": "contrastMode", "value": 1 }],
      "params": [
        {
          "parameter": "contrast",
          "attribute": "curveScale",
          "encoding": "power_contrast_float",
          "algorithm": "power",
          "range": [0.01, null],
          "accepts": { "range": [0.01, null] }
        },
        {
          "parameter": "contrast_pivot",
          "attribute": "pivot",
          "encoding": "uniform_rgb_float"
        }
      ]
    }
  ]
}
```

下面两个独立对象分别是填入某个模式 `params[]` 数组的单条映射示例：

```json
{
  "parameter": "offset",
  "attribute": "outputMin",
  "encoding": "uniform_rgb",
  "accepts": { "range": [0.0, null] },
  "derived": [
    { "attribute": "outputMax", "encoding": "shift_rgb", "value": 1.0 }
  ]
}
```

```json
{
  "parameter": "gamma",
  "attribute": "adv_contrast",
  "encoding": "identity_float",
  "range": [0.01, null],
  "target_only": true,
  "accepts": {
    "values": [1.5, 2.0],
    "requires": { "gain": [1.0, 1.25, 2.0], "offset": [0.0] }
  },
  "derived": [
    { "attribute": "adv_base", "encoding": "constant", "value": 1.0, "range": [0.01, null] },
    { "attribute": "adv_brightness", "encoding": "power", "parameter": "gain", "range": [-10.0, 10.0] }
  ]
}
```

### 扩展或新增 CC 节点配置的步骤

1. 在 Maya 中加载对应插件并创建目标 CC 节点，记录大小写准确的节点类型、插件模块名、颜色输入/主输出/分量输出插槽、模式开关属性及取值、参数原生属性名与类型、中性值、硬范围。面板显示名称不能代替真实属性名。
2. 在 `config/colorCorrection/` 新建 `<node_type>.json`，文件名与 `node_type` 完全一致；`renderer` 使用已注册标识并与目标材质配置一致。同一渲染器多个材质共用一种 CC 时只需一份节点文件。
3. 指定方向：已有默认目标时把新增源节点设为 `default_target: false`；同一节点多个模式写入同一文件并用互斥 `when` 区分，按优先级把允许写入的模式列入 `target_modes`；不能安全写入的模式填写 `unsupported_reason` 且不列入 `target_modes`。
4. 为每个模式映射通用参数：先用灰阶和彩色输入区分直接映射、乘法/加法、曝光档数或 HSV 向量分量；只有确认可表示的才标记为可写，未验证或近似映射用 `writable: false` 保留检测。现有编码和算法够用则只改 JSON；需要新编码、新算法或新通用参数时必须扩展 Python 与测试。
5. 按[校验](#validation)运行独立 CC 校验、完整 Config Validation 与测试，并用固定输入对比直通、中性和非中性转换结果；验证方法见[颜色校正转换规格](COLOR_CORRECTION_zh.md)与验证报告。

<a id="cc-validation"></a>

**独立校验（仅 CC 目录）**：只检查 CC 目录存在性、`common.json`、节点字段、编码与通用参数类型匹配、算法、范围、`accepts`、`derived`、`target_modes` 和每渲染器唯一 `default_target`；不检查注册表成员、材质交叉引用、`bumpNormal.json` 或 Maya 实际属性/硬范围。任一错误会使整套 CC 配置无法加载。

```shell
python -B -c "from material_convert.core.config.schema import validate_color_correction_files as check; errors = check(); print(*errors, sep='\n'); raise SystemExit(bool(errors))"
```

---

<a id="builder-config"></a>
## 9. Builder 配置

`config/builder_naming.json` 控制 Material Builder / Batch Builder 的节点命名、快速选择集名称、`layeredTexture` 初值与完整链 `ramp` 停靠点（示例见 [`config/builder_naming.json`](../../config/builder_naming.json)）。

### 字段

<a id="builder-naming"></a>

```json
{
  "default_name": "Material",
  "qss_prefix": "QS_",
  "prefix": {
    "material": "M_",
    "p2d": "p2d_",
    "file": "tex_",
    "layered": "lyr_",
    "ramp": "ramp_",
    "cc": "cc_",
    "bump": "bump_",
    "nrm": "nrm_",
    "disp": "disp_"
  },
  "suffix": {
    "color": "_color",
    "rough": "_rough",
    "disp": "_disp",
    "bump": "_bump",
    "nrm": "_nrm",
    "sss": "_sss",
    "metallic": "_metallic",
    "opacity": "_opacity",
    "emission": "_emission",
    "transmission": "_transmission",
    "sheen": "_sheen",
    "reflection": "_reflection"
  },
  "layered_blend_modes": [6, 1, 1],
  "layered_colors": [[1, 1, 1], [1, 1, 1], [0.5, 0.5, 0.5]],
  "ramp_stops": [
    [0.0, [0.0, 0.0, 0.0]],
    [1.0, [1.0, 1.0, 1.0]]
  ]
}
```

| 字段 | 类型 | 必填 | 默认值/约束 | 用途 |
|---|---|---|---|---|
| `default_name` | string | 否（Builder UI 初始名称） | `"Material"` | Builder 名称输入框初值 |
| `qss_prefix` | string | Builder 需要 | `"QS_"` | 快速选择集命名前缀，实际名称为 `<qss_prefix><材质节点名>` |
| `prefix` | object | Builder 需要 | 无 | 节点命名前缀表；Builder 实际读取 `material`、`p2d`、`file`、`layered`、`ramp`、`cc`、`bump`、`nrm`、`disp` |
| `suffix` | object | Builder 需要 | 无 | 节点命名后缀表；缺键按空字符串处理。实际使用键包括 `color`、`rough`、`sss`、`metallic`、`opacity`、`emission`、`transmission`、`sheen`、`reflection`、`disp`；`bump` / `nrm` 后缀列在文件中但当前 Builder 凹凸/法线节点只使用前缀，不使用后缀 |
| `layered_blend_modes` | array of integer | Builder 需要（与 `layered_colors` 同时存在时长度必须相等） | 无 | 按索引写入 `layeredTexture.inputs[i].blendMode` |
| `layered_colors` | array of `[r, g, b]` | Builder 需要 | 无 | 按索引写入 `layeredTexture.inputs[i].color`（`double3`） |
| `ramp_stops` | array of `[position, [r, g, b]]` | 推荐 | 无有效项时回退 `0.0` 黑色 → `1.0` 白色并记构建 issue | 完整链标量通道 `ramp` 的 `colorEntryList[i].position` / `.color` 停靠点 |

- Builder 节点名由 `prefix[类型] + 材质基名 + suffix[通道]` 组成；材质节点使用 `prefix.material`、`p2d` 节点使用 `prefix.p2d`、`file` 节点使用 `prefix.file`，颜色通道等再按通道追加后缀。
- `layered_blend_modes` 与 `layered_colors` 都只写已有的索引：层数超过配置数组长度时多余层保持 Maya 默认；两者长度不一致时离线校验报 ERROR。
- `ramp_stops` 中无效条目会被跳过并记构建 issue；所有条目都无效时回退黑→白并记 issue；写停靠点失败也会记构建 issue，不静默成功。
- 离线校验对 `builder_naming.json` 只检查文件存在/JSON 与 `layered_colors`/`layered_blend_modes` 长度一致；`prefix`/`suffix` 键缺失会在 Builder `create_node` 时引发运行时错误。

### Builder 通道与构建链路

<a id="builder-channels"></a>

Builder 只支持以下已实现通道策略，通道名是通用属性名：

| 输入通道 | 构建方式 | 完整链（`use_full_chain: true`） | 其他行为 |
|---|---|---|---|
| `baseColor` | `file` → 目标材质颜色属性（或目标默认 CC + `layeredTexture`） | `file.outColor → CC.input`、`CC.output → layeredTexture.inputs[1].color`、`layeredTexture.outColor → 材质属性` | 需要目标 `baseColor` 非空映射；把配对权重属性设为 1；应用该通道的 `builder_prerequisites`，失败记构建 issue |
| `subsurfaceColor` | 同颜色通道 | 同颜色通道 | 同上；通道分组后缀 `sss`，实际目标 CC 仍使用默认目标 |
| `emissionColor` | 同上 | 同上 | 后缀 `emission` |
| `transmissionColor` | 同上 | 同上 | 后缀 `transmission` |
| `fuzzColor` | 同上 | 同上 | 后缀 `sheen` |
| `specularColor` | 同上 | 同上 | 后缀 `reflection` |
| `specularRoughness` | `file.outAlpha → 材质属性`（经 `smart_connect` 适配类型） | `file.outAlpha → ramp.vCoord`，`ramp.outAlpha → 材质属性`（停靠点来自 `ramp_stops`） | 支持 `channel_options.specularRoughness.invert`（扫描到的 Glossiness 通道会置该选项，开启 `file.invert = 1`）；应用该通道 `builder_prerequisites` |
| `metallic` | `file.outAlpha → 材质属性` | 恒直连，不参与完整链 | 声明 `metallic_model` 时改由联合金属模型消费，不再直接连接 |
| `opacity` | `file.outAlpha → 材质属性` | 恒直连，不参与完整链 | 目标 `opacity` 可能是颜色属性，`smart_connect` 自动回退颜色输出 |
| `normal_bump` | 创建独立凹凸/法线节点或写材质内嵌属性 | 不适用 | 模式默认 normal，可由 `channel_options.normal_bump.mode = "bump"` 指定；使用目标渲染器 `bumpNormal.json` 段；缺少段/映射/目标材质 `normal_bump` 映射时记构建 issue |
| `displacementTexture` | `file → 置换节点 → SG` | 2 层 `layeredTexture` 转接 | 需要材质 `displacement.node_type` 与 `displacementTexture`；缺失时记构建 issue |

- 未识别的输入通道记构建 issue `unsupported builder channel`，不创建节点；目标材质缺少该通道映射记 `no target attribute mapping` issue。
- Builder 读取材质 `material.prerequisites` 并在创建目标材质后应用；材质级前置条件失败会中止该材质构建并把原因记入结果；通道级 `builder_prerequisites` 失败仅告警。
- Builder 构建的 `file` 节点统一创建并连接同材质共享的 `place2dTexture`；`make_tex` 固定为 Maya `file` 节点，暂不配置渲染器自带纹理节点。标量通道与置换的 `file` 会设 `alphaIsLuminance = 1`，bump 模式设 `alphaIsLuminance = 1` 而 normal 模式不设；普通颜色通道不设该属性。
- 完整链与简单直连的切换只影响上表标注的通道（颜色通道的 CC + layered 链、`specularRoughness` 的 ramp 链、置换的 layered 链）；`metallic` 与 `opacity` 恒直连。
- 每个材质构建在单个 Undo chunk 中执行；`use_qss` 开启时把所有新建节点加入快速选择集并选中新材质；Batch Builder 外层 Undo chunk 与单次构建 chunk 嵌套合并，逐材质失败隔离并汇总 `BuildResult`（`built`、`issues`、`failures`）。

---

<a id="texture-channels"></a>
## 10. 纹理通道配置

`config/texture_channels.json` 是 Batch Builder 文件名扫描与 Colorspace Name Driver 共用的通道定义（示例见 [`config/texture_channels.json`](../../config/texture_channels.json)）。

### 结构与字段

<a id="texture-channel-fields"></a>

```json
{
  "extensions": [".png", ".jpg", ".jpeg", ".exr", ".tif", ".tiff", ".tx", ".hdr"],
  "ignore_keywords": ["preview", "thumb", "render", "swatch"],
  "channels": {
    "BaseColor": {
      "aliases": ["basecolor", "albedo", "diffuse", "color"],
      "common_attr": "baseColor",
      "type": "color"
    },
    "Glossiness": {
      "aliases": ["glossiness", "gloss"],
      "common_attr": "specularRoughness",
      "type": "float",
      "invert": true
    },
    "Roughness": {
      "aliases": ["roughness", "rough"],
      "common_attr": "specularRoughness",
      "type": "float",
      "priority": 1
    },
    "Normal": {
      "aliases": ["normal", "normalmap", "nrm"],
      "common_attr": "normal_bump",
      "type": "normal",
      "priority": 1
    }
  }
}
```

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `extensions` | array of string | 是（扫描器） | `[]` | 带点扩展名列表，比较前转小写；不在列表中的文件被忽略（不进入 unparsed） |
| `ignore_keywords` | array of string | 否 | `[]` | 小写文件名 token；扫描器跳过含这些 token 的文件（视为作品/预览图，不进入材质分组也不报 unparsed）。只作用于 Batch Builder 扫描器，不作用于 Colorspace 的 Name Driver |
| `channels` | object | 是 | 无 | 键为通道名（显示与选项名），值必须为对象；空 `channels` 对校验/扫描有效但无法识别通道 |
| `channels.<name>.aliases` | array of string | 是（有效通道） | `[]` | 文件名匹配别名；小写、忽略 `-` 与空格后参与匹配；空别名列表无法命中 |
| `channels.<name>.common_attr` | string | 是 | 无 | 非空通用属性名；必须在 `material/common.json` 中声明，否则离线校验 ERROR |
| `channels.<name>.type` | string | 是（推荐） | 无 | 通道类别；扫描器用它推导选项：`normal` / `bump` 写入 `options.mode`，其他类型无 mode；Colorspace Name Driver 把它映射为角色：`color` → `srgb`，其他所有类型（如 `float`、`normal`、`bump`、`displacement`）→ `raw`；Builder UI 按此分组显示：`color` 为 Color，`float` 为 Scalar，`normal`/`bump`/`displacement` 为 Geometry，未知类型为 Other |
| `channels.<name>.priority` | integer | 否 | `0` | 同材质同通道出现多个候选时的优先级，高者胜出（用于 Roughness 胜过 Glossiness、Normal 胜过 Bump 等） |
| `channels.<name>.invert` | boolean | 否 | `false` | 命中该通道时在候选 `options` 中置 `invert: true`；Builder 只对 `specularRoughness` 标量通道据此开启 `file.invert`（Glossiness 反相为 Roughness） |

### 文件名匹配规则

<a id="texture-matching"></a>

1. **归一化**：文件名去扩展名后的 stem 转小写，把 `-`、空格、`(`、`)` 转为下划线；别名也转小写并去掉 `-`、空格。短别名按完整下划线 token 参与匹配（例如 `col` 不会匹配 `school`）。
2. **匹配优先级**：最长别名优先。先匹配完整 token；再匹配 `别名+数字` 或 `别名+数字+k`（如 `nrm16` → `nrm`、`rough4k` → `rough`、`s050` → `s`）；长度不小于 4 的别名还允许忽略下划线在非字母数字边界处匹配（`met_allic` → `metallic`）。
3. **所有命中都用于剔除**：一个文件名命中的全部通道标记都会从材质名剔除；`(` / `)` 也作为分隔符。
4. **整套共有关键词**：同一目录中至少 3 个文件且某别名 token 出现在至少 60% 的文件中（如整套以 `_METALNESS` 结尾）时，视为整套共有后缀，不作为单文件通道证据，并从材质名剔除。只有别名 token 参与判定，资产名本身不会剥离。忽略共有 token 后若没有任何文件能解析出通道，扫描器对该目录回退到只用会话 `Ignore` 的原始行为。
5. **重复通道裁决**：同一材质分组中同一 `common_attr` 的多个候选按 `(位深/分辨率, priority, 文件名排序)` 比较：高位深/分辨率优先，其次高 `priority`，再其次保留字典序靠前的文件。位深/分辨率从文件名标记读取（`nrm16`、`16bit`、`2K` 等；孤立 `_16` 默认视为资产编号，可通过 Batch Builder 的 Standalone bit-depth tokens 显式声明）；不读取图片像素或文件头。被丢弃候选计入 `conflicts`。
6. **材质名分组**：剔除命中标记和共有 token 后的基础名为材质名；为空时回退 `Material`。递归扫描时每个子目录独立做共有词判定后再合并；Batch Builder 还可按目录分开/合并分辨率变体，属于扫描选项而非 config 字段。
7. **忽略词**：`ignore_keywords` 只按归一化后的完整 token 匹配，命中文件直接跳过，不进入 `unparsed`；`page` 等不应随意加入。

### 会话级自定义通道名与忽略 token

<a id="texture-session-overrides"></a>

Batch Builder 的 **Custom Channel Names** 面板（默认折叠、不写盘）通过 `ConfigLoader.set_session_overrides(aliases, ignores)` 生效，Colorspace 与 Batch Builder 共用同一个 `ConfigLoader`：

| 面板写法 | 效果 |
|---|---|
| `BaseColor = d, skin` | 该通道**替换** `texture_channels.json` 中配置的别名列表；通道名大小写不敏感，逗号分隔，多余空格/尾随逗号忽略 |
| `BaseColor =`（留空） | 该通道沿用 JSON 配置的别名 |
| `Ignore = g, metalness` | 额外 token 永不作为通道标记，并从材质名剔除；同时与自动整套共有词判定叠加 |
| `# ...` | 整行或行尾注释 |

- 会话别名仅替换已有通道，不新增通道；未知通道名只提示不生效；会话覆盖在点击 Scan Directory 时重建扫描器，Colorspace 每次扫描前重建 Name Driver；两者判定一致。
- 单字母 `d`/`b`/`s`/`g` 等没有内置别名表，写入面板后就是普通别名（任意位置可匹配，支持“字母+数字”），但也没有内置防误报，需要 `Ignore` 排除误判 token。
- 离线 schema 对 `texture_channels.json` 目前只校验文件存在、`channels` 项为对象、`common_attr` 存在且为已声明通用属性；`aliases`、`type`、`priority`、`invert`、`extensions`、`ignore_keywords` 由运行时消费，修改后需通过扫描测试与手动验证。

---

<a id="colorspace-config"></a>
## 11. 色彩空间配置

`config/colorSpace.json` 提供 Colorspace 标签页自动匹配所需的两个映射：文件名/下游通道命中的内部角色，以及内部角色到 Maya 实际可用色彩空间名称的别名候选（示例见 [`config/colorSpace.json`](../../config/colorSpace.json)）。

### 字段

<a id="colorspace-fields"></a>

```json
{
  "commonAttributeRoles": {
    "srgb": [
      "baseColor", "specularColor", "transmissionColor", "subsurfaceColor",
      "coatColor", "fuzzColor", "emissionColor"
    ],
    "raw": [
      "metallic", "roughness", "specularRoughness", "normal_bump",
      "displacementTexture", "opacity"
    ]
  },
  "colorSpaces": {
    "srgb": {
      "aliases": [
        "Utility - sRGB - Texture",
        "sRGB - Texture",
        "sRGB"
      ]
    },
    "raw": {
      "aliases": [
        "Utility - Raw",
        "Raw",
        "Non-Color",
        "Data"
      ]
    }
  }
}
```

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `commonAttributeRoles` | object | 是（自动匹配需要） | 无 | 键为内部角色名（如 `srgb`、`raw`），值为通用属性名关键词数组；属性名归一化规则为小写并移除下划线和连字符 |
| `commonAttributeRoles.<role>` | array of string | 是 | 无 | 列为该角色的通用属性名；加载时会自动扩展：遍历所有已发布材质配置，若某通用属性属于该角色且其原生属性映射非空，则把原生属性名按同样规则归一化后追加到角色关键词列表，无需针对新渲染器手工维护 |
| `colorSpaces` | object | 是（解析需要） | 无 | 键为角色名；每个角色必须有 `aliases` 数组 |
| `colorSpaces.<role>.aliases` | array of string | 是 | 无 | Maya 颜色管理输入空间名称候选列表，按顺序匹配；值为精确名称（大小写敏感），解析器返回当前 Maya `colorManagementPrefs(q=True, inputSpaceNames=True)` 中第一个可用候选；全部不可用时该角色不可解析，结果状态为 `INVALID`，不静默回退其他色彩空间 |

### 匹配与解析规则

<a id="colorspace-matching"></a>

- **Name Driver**：取 file 节点的 basename，去扩展名后归一化，使用 `texture_channels.json` 的通道别名（含会话覆盖）按与 Batch Builder 完全相同的规则匹配（同目录共有别名 token 规则同样适用）；命中通道的 `type` 映射为角色：`color` → `srgb`，其余类型 → `raw`；若一个文件名命中不同角色的多个通道则结果为 `AMBIGUOUS`，无命中为 `NO_MATCH`。Name Driver 不应用 `ignore_keywords`/`extensions`。
- **Channel Driver**：从 file 节点向下游 BFS 追踪所有连接，遇到着色器节点时记录目标材质属性名；跳过 `file`/`place2dTexture` 节点和 Maya 默认记账节点（`defaultTextureList1` 等）；追踪深度上限 4，节点预算 1000。归一的属性名匹配 `commonAttributeRoles` 扩展后的关键词；命中一个或多个角色，多个冲突角色为 `AMBIGUOUS`。证据被截断（深度/预算/读取错误）时 `evidence_complete = false`。
- **综合状态**：任一 driver 为 `AMBIGUOUS` → `AMBIGUOUS`；两者都命中同一角色 → 用该角色；两者命中不同角色 → `CONFLICT`；仅一方命中 → 用该角色，但仅有 Channel Driver 命中且证据不完整时降级为 `AMBIGUOUS`（需人工确认）；都未命中 → `UNMATCHED`；角色无法解析为 Maya 可用空间 → `INVALID`。
- **应用**：只有 `MATCHED` 的结果会被自动写入 `file.colorSpace`；Apply 前若启用重新校验，会按当前场景重新匹配，过期的建议计入 `stale` 不写入；整批应用在一个 Undo chunk 中。手动指定色彩空间从 Maya 实际可用输入空间选择，不读取匹配配置。
- **同名/共有词**：同一目录下被至少 60% 且至少 3 个场景 `file` 节点共有的别名 token 视为整套后缀，不作为单文件文件名证据；若忽略后该目录没有任何文件名能解析出角色，则只用会话 `Ignore`；显式 `Ignore` 始终优先。`Custom Channel Names` 的会话覆盖同时影响 Colorspace，每次扫描前重建 Name Driver。
- 离线 schema 当前不校验 `colorSpace.json`；请确保 `commonAttributeRoles` 与 `colorSpaces` 的角色名一致，并保持结构为上述类型，否则自动匹配会产生 `INVALID` 或运行时读取错误。

---

<a id="validation"></a>
## 12. 校验

<a id="offline-validation"></a>
### 离线结构校验（无 Maya）

`core/config/schema.py` 的 `run_all()` 在任何 Maya 节点创建前运行，报告文件名和字段路径。Config Validation 会先运行它，并把 ERROR 映射为 ERROR、WARN 映射为 WARN。

| 范围 | 检查内容 |
|---|---|
| 渲染器注册表 | 文件存在/JSON、顶层与字段集合、重复 JSON 键、`renderers` 非空、ID 非空且非 `common`、字段类型/默认值、`short_name` 非空、布尔严格、插槽标识符与互不冲突、`native_patterns` 唯一标识符；注册表损坏时不级联 unknown renderer |
| 材质文件 | 顶层对象、`material` 对象、`node_type` / `uiPanel_display_name` / `renderer` 非空字符串、渲染器已注册且非原生、`plugin` 字符串、`invert` 为对象、重复 `node_type`、`material.metallic_model` 字段集合/类型/数值范围/必需映射、`material.emission_scale` 固定正数/`number`/`switch` 结构、非有限或非正除数与不完整开关映射、`displacement.vector_inputs` 唯一合法标识符、`fold_weight` 引用与映射约束、`limitations` 通道/属性/启用条件/消息、属性段为对象且映射值为字符串（`vector_inputs` 例外）、段内 `prerequisites` 对象及 `attribute`/`value` 必填与属性名非空 |
| 材质交叉引用 | 属性段中非空通用属性键未在 `material/common.json` 声明报 WARN；`texture_channels.json` 的每个通道必须为对象且 `common_attr` 非空并存在于通用属性集合；`bumpNormal.json` 与 CC 中非原生渲染器必须有对应材质配置 |
| `bumpNormal.json` | 顶层对象、`common` 对象、渲染器段必须注册且为对象、`bump`/`normal` 段对象、`is_material_attribute` 布尔、独立节点模式 `node_type`/`input`/`output` 非空字符串、可选字符串字段类型、`is_normal` 与 `is_normal_value` 成对且值非空、`normal_space` 为非空对象且值属于开关取值集合、`extra_nodes` 为数组且每项对象含非空 `node_type`/`path`、可选 `output`/`scale`/`file_source` 字符串 |
| `colorCorrection/common.json` | 顶层只允许 `parameters` 对象；参数名非空、字段集合严格、`type` 为 `rgb`/`float`、`combine` 与类型兼容、`neutral` 形状与有限性、仅 `contrast_pivot` 允许 `null`；`period` 等未知字段报 ERROR |
| `colorCorrection/<node_type>.json` | 字段集合严格、`node_type` 与文件名一致且不重复、`renderer` 已注册、`plugin`/`input`/`output` 非空、`input_mask` 存在时非空、`output_roles` 键/属性名唯一且不等于 `output`、`default_target` 布尔且每个 `renderer` 恰好一个 `true` 并至少一个 `target_modes`、`modes` 结构、`when` 条件类型/重复/冲突/模式互斥、`unsupported_reason` 非空且禁止作为目标模式、`params` 映射字段集合/参数声明/编码类型匹配/编码专用限制/`algorithm` 值域/`fixed_pivot` 仅 linear 且与 `contrast_pivot` 二选一、`range` 格式、`hue_degrees` 的 `period`/`center`、`writable`/`target_only` 布尔、`accepts` 字段与数值、`derived` 编码/字段互斥/联动组合、`target_modes` 引用与重复；任一错误整目录不加载 |
| `builder_naming.json` | 文件存在/JSON；`layered_colors` 与 `layered_blend_modes` 均为数组时长度必须相同 |
| `texture_channels.json` | 文件存在/JSON；通道对象与 `common_attr` 交叉引用（见上） |

**当前未纳入离线 schema 的文件/字段**：`colorSpace.json`；`texture_channels.json` 的 `extensions`/`ignore_keywords` 以及通道 `aliases`/`type`/`priority`/`invert` 字段形态；`builder_naming.json` 除长度不一致外的字段形态；`material.prerequisites`（材质级）与 `builder_prerequisites` 的字段形态；材质元数据中的未知字段。它们由加载器和运行时消费，修改后必须结合运行时与测试验证。

<a id="maya-validation"></a>
### Maya 内配置校验（Config Validation）

重启工具后在 Maya 的 **Log 标签页 → Config Validation** 执行 `ConfigValidator.validate_all()`：

1. 先运行上述完整离线校验。
2. 按材质配置校验：查插件 `pluginInfo`，未加载则尝试 `loadPlugin`；**插件无法加载时该组标记 SKIP 并跳过，不产生 ERROR/WARN**。创建临时材质节点（`shadingNode(..., asShader=True)`），逐一核对所有映射属性、金属度模型属性、材质与属性级 `prerequisites`、`invert` 开关属性，以及 `displacement` 的向量输入、纹理输入、强度、输出、`file_source`（临时 `file`）和 `lyr_src`（临时 `layeredTexture`）；`displacementShader` 会记录 INFO 但仍创建临时节点核对属性。
3. 校验 `bumpNormal.json`：按段创建临时节点（独立节点用 `asUtility=True`，内嵌模式用对应材质节点），核对 `scale`/`input`/`output`/`is_normal`、`file_source`，以及 `extra_nodes` 的 `path`/`output`/`scale`/`file_source`；共用 `common` 默认值的字段记 SKIP 提示。
4. 校验 CC 节点：创建临时 utility 节点，核对 `input`/`output`/`input_mask`/`output_roles` 属性存在；检查模式条件属性的类型（bool/enum/整数/浮点）和枚举范围；检查映射与 `derived` 原生属性类型（`rgb` 期望 `float3`/`double3`，`float` 期望 `float`/`double`）及声明范围是否超出 Maya 属性硬最小/最大值。
5. 所有临时节点在 `finally` 中删除；结果按 OK / ERROR / WARN / SKIP / INFO 汇总进入日志表。

插件不可用的 SKIP 只表示本次环境无法验证该插件，应安装插件后复测。Config Validation 不替代离线 CC 独立校验或运行时通道测试。

<a id="validation-commands"></a>
### 验证命令与流程

在源码仓库根目录运行：

```shell
python -m pytest tests/ -v
```

```shell
mayapy -m unittest discover -s tests/mayapy -t tests -v
```

- 纯 Python 测试（`tests/*.py`）在 CI 运行，覆盖 schema、加载器、映射、转换与 Builder 逻辑；Maya 集成测试（`tests/mayapy/`）使用真实 Maya 节点与可用插件，按环境跳过不可用插件组。
- 修改或新增节点类型前可先在 Maya 中临时验证类型名（验证后立即删除临时节点）：

```python
import maya.cmds as cmds
node = cmds.shadingNode("YourMaterialType", asShader=True)
cmds.delete(node)
```

- 最后在 Maya 中重载工具，执行一次真实材质转换与构建（覆盖属性、凹凸/法线、CC、置换链路），核对日志中的 WARN/issue 和结果状态。`node_type` 拼写错误、`renderer` 未注册/为原生分组、属性名拼写错误、`normal_space` 配置错误、CC `period`/`center`/`range` 不符等常见问题会分别由离线校验、Config Validation 或转换日志报告。

---

<a id="extension"></a>
## 13. 扩展

<a id="add-material"></a>
### 新增材质类型

在现有通用转换能力内新增材质类型只需添加 `config/material/<NodeType>.json`：

1. 在 Maya 中确认节点类型精确拼写及所在插件。
2. 创建 JSON，填写必需的 `node_type`、`uiPanel_display_name`、已注册且非原生的 `renderer`；按需填写 `plugin`、`short_name`、`output`、`prerequisites`、`invert`、`fold_weight`、`emission_scale`、`limitations`、`builder_prerequisites`、`metallic_model` 和属性映射段。
3. 不需要在 Python 中注册，Builder 下拉框会自动出现该材质类型。
4. 如果该材质需要 Builder 尚未实现的普通属性通道策略，仍需扩展 Python 与测试；颜色/标量/凹凸/置换已有策略可直接复用。

<a id="add-renderer"></a>
### 新增渲染器

在现有通用能力内（既有属性、凹凸/法线映射、CC 编解码/算法、置换、Maya `file` + `p2d` 纹理链、已实现的 Builder 通道策略、配置化金属度模型）新增渲染器只需修改 JSON，步骤：

1. 在 `config/renderers.json` 添加渲染器条目（至少 `{}`，按需配置 `short_name`、`alpha_is_luminance`、`surface_slot`、`displacement_slot`、`native_patterns`）。
2. 在 `config/material/` 添加材质 JSON，`material.renderer` 使用该标识，填写属性映射、插件、可选置换与联合金属模型等。
3. 按需在 `config/bumpNormal.json` 添加同名 `renderer` 段，在 `config/colorCorrection/` 添加 `<node_type>.json` 并设置 `default_target`（该渲染器的首个节点设为 `true`，其他设为 `false`）。
4. 运行离线 schema、Config Validation 与测试；确认注册表交叉引用、材质必需映射和 CC 默认目标唯一。若需要新的 Builder 通道策略、CC 编码/算法或渲染器自带纹理节点，则必须扩展 Python 与测试。

<a id="add-cc-node"></a>
### 新增或扩展 CC 节点

按上文[扩展或新增 CC 节点配置的步骤](#cc-node-config)执行，核心是：确认真实节点属性、创建 `<node_type>.json`、确定源/目标方向与互斥 `when` 模式、只写已验证的编码/算法/守卫，运行独立 CC 校验与完整 Config Validation。新增 CC 编码或算法需要修改 `core/config/cc_encoding.py`、`schema.py`、`loader.py`、`core/conversion/cc_mapping.py` / `cc_algorithms.py` 与测试，并更新本指南与转换规格。

<a id="add-texture-channel"></a>
### 扩展纹理通道、色彩空间与 Builder 命名

- **通道/别名**：修改 `config/texture_channels.json` 的 `channels`、`aliases`、`type`、`priority`、`invert`；`common_attr` 必须是 `common.json` 已声明属性。临时试验优先用 Batch Builder 的 `Custom Channel Names` 会话覆盖，确认后再固化到 JSON。
- **色彩空间**：在 `config/colorSpace.json` 的 `colorSpaces.<role>.aliases` 中添加 Maya 实际可用输入空间名称（精确匹配），必要时在 `commonAttributeRoles` 增加通用属性名；原生属性名由材质配置自动扩展。修改后刷新 Colorspace 标签页并验证 `MATCHED`/`INVALID` 状态。
- **Builder 命名与初值**：修改 `config/builder_naming.json` 的 `prefix`/`suffix`/`qss_prefix`/`layered_*`/`ramp_stops`；新增 Builder 通道策略仍需 Python。

<a id="extension-checklist"></a>
### 修改后检查清单

- [ ] `renderers.json` 已注册目标渲染器且不是原生分组误用；插槽、缩写、Alpha Is Luminance、`native_patterns` 已按需设置。
- [ ] 材质 JSON 必需字段完整；属性段键名与 `common.json` 完全一致；不支持项写 `""` 或省略；`invert`、`prerequisites`、`builder_prerequisites`、`fold_weight`、`emission_scale`、`limitations`、`metallic_model` 按实际语义填写。
- [ ] `displacement` 的 `node_type`/`displacementTexture` 及其他字段符合目标节点；`vector_inputs` 已列全向量输入。
- [ ] `bumpNormal.json` 的 bump/normal 模式判别、共享类型开关、`normal_space`、`extra_nodes`、`file_source` 与 Builder `default_scale` 已核对。
- [ ] CC 节点文件名与 `node_type` 一致；每渲染器唯一默认目标；模式互斥；编码、算法、`range`、`accepts`、`derived`、`output_roles`、`input_mask` 语义已验证；未支持参数通过 `writable: false` 或 `unsupported_reason` 明确标记。
- [ ] `texture_channels.json`/`colorSpace.json`/`builder_naming.json` 的字段与消费代码一致；会话覆盖未被误当作持久配置。
- [ ] 运行离线校验（包括 CC 独立校验）、Maya Config Validation（插件不可用 SKIP 需在可用环境复测）、`pytest` 与本地 Maya 集成测试，并在 Maya 内完成一次真实转换/构建验证。
