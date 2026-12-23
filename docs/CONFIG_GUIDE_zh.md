# 渲染器 JSON 配置编写指南

**简体中文** | [English](CONFIG_GUIDE.md)

## 概述

本工具的**属性映射采用配置驱动**：所有渲染器属性映射定义在 `config/` 目录的 JSON 文件中，Python 业务代码不硬编码渲染器名称、属性名或专属分支（转换算法本身由代码实现）。`config/renderers.json` 统一声明合法渲染器、节点命名缩写、Alpha Is Luminance 策略和 Maya 原生分组。在现有通用转换能力内（既有属性/CC/bump 映射、Maya `file` + `p2d` 纹理链和已实现的 Builder 通道策略），新增材质类型只需添加 `config/material/` JSON；新增渲染器只需注册条目并添加材质及可选的 bumpNormal/CC/displacement 配置，无需修改 Python。新增 Builder 通道策略、CC 编码/算法或渲染器自带纹理节点等通用能力仍需扩展代码与测试。

**数据流：**

```
源材质属性 → [源 JSON 配置] → 通用格式 → [目标 JSON 配置] → 目标材质属性
```

### 核心配置文件

| 文件 | 必要性 | 作用 | 缺失/错误时的行为 |
|---|---|---|---|
| `config/renderers.json` | **必选** | 渲染器注册表：合法标识、节点命名缩写、Alpha Is Luminance 策略、Maya 原生分组 | 加载器记录 ERROR，不发布依赖注册表的材质/bumpNormal/CC 配置；不退回内置名单，也不产生大量 unknown renderer 级联错误；独立非渲染器配置仍加载 |
| `config/material/<NodeType>.json` | **必选** | 材质节点元数据 + 属性映射 + 置换配置 | 工具完全不认识该材质；`renderer` 未注册或为原生分组时加载器与校验均报 ERROR |
| `config/bumpNormal.json` | 强烈推荐 | 凹凸/法线节点映射（源按节点类型，目标按 `renderer`） | 转换时跳过凹凸/法线处理；未注册 renderer 或非原生段无对应材质配置时报 ERROR |
| `config/colorCorrection/` | 强烈推荐 | 颜色校正（CC）节点映射（源按节点类型，目标按 `renderer`） | 加载器记录 ERROR 且整目录不加载，所有 CC 节点不被识别，按普通连接把上游插槽转到目标材质属性；详见[转换规格](CONVERSION_SPEC_zh.md#cc-missing-config) |

> `renderer` 键是配置之间的关联纽带：材质 JSON 中声明的 `renderer` 值必须是 `renderers.json` 已注册的标识，并用于在 `bumpNormal.json` 和 `colorCorrection/` 中查找对应配置。

### 渲染器注册表 `config/renderers.json`

```json
{
  "renderers": {
    "arnold": {
      "short_name": "ai"
    },
    "redshift": {
      "short_name": "rs",
      "alpha_is_luminance": false
    },
    "vray": {},
    "maya": {
      "native": true
    }
  }
}
```

| 字段 | 类型 | 必填 | 默认值 | 用途 |
|---|---|---|---|---|
| `renderers` | object | 是 | 无 | 渲染器注册表，顶层唯一允许字段，必须为非空对象 |
| `renderers.<id>` | object | 是 | 无 | 以渲染器标识为键的条目；允许空对象 `{}` |
| `short_name` | string | 否 | renderer ID | 渲染器级节点命名缩写，见下文 |
| `alpha_is_luminance` | boolean | 否 | `true` | 转换成功后是否执行 Alpha Is Luminance 自动开启 |
| `native` | boolean | 否 | `false` | 是否为 Maya 原生节点分组（无独立材质配置） |

规则：

- 右侧未知字段一律 ERROR；布尔字段必须是真正的 `boolean`（不接受字符串或数字）；`short_name` 声明时必须为非空字符串；`common` 是现有配置保留名，不可用作渲染器标识。
- 已注册但尚无任何配置引用的渲染器**允许存在**，不报 ERROR/WARN，便于先注册再逐步添加材质与节点配置。
- 材质和 CC/bumpNormal 引用未注册渲染器报 ERROR；`native: true` 分组可没有材质配置，但不能用作 `material.renderer`。非原生 CC/bumpNormal 段必须存在同 `renderer` 的材质配置；同一渲染器可有多个材质和多个 CC 节点（保留每渲染器唯一 `default_target` 规则）或完全省略 CC/bumpNormal/displacement 配置（沿用现有降级行为）。
- `short_name` 是**渲染器级节点缩写**：bump/normal `{源节点}_{short}{Bump|Nrm}`、CC `{源CC}_{short}`、置换 `{源材质}_{short}Disp`；缺失时回退为 renderer ID。材质 JSON 的 `material.short_name` 是**材质级转换后命名后缀**，两者互不替代。当前配置下 Arnold `ai`、Redshift `rs`、V-Ray 默认 `vray`、Maya 原生分组默认 `maya`。
- `alpha_is_luminance` 控制目标渲染器是否在转换及全部 SG 接线成功后自动开启上游纹理的 `alphaIsLuminance`（opacity 豁免、递归追踪与失败记入 `issues` 的行为不变）。`false` 时在扫描前记 DEBUG 并跳过，不计入 `issues`；默认 `true`，现有配置中 Redshift 显式为 `false`，Arnold/V-Ray 沿用默认 `true`。
- `plugin` 不进入注册表：材质插件仍在 `material.plugin`，CC 插件仍在 CC 文件的 `plugin`；一个原生分组可同时包含无需插件的 `bump2d` 与需要 `lookdevKit` 的 `colorCorrect`。
- `renderers.json` 禁止重复 JSON 键：顶层字段、渲染器 ID 与渲染器条目内部字段都会被检查。即使重复键的值完全相同也按 ERROR 处理，错误信息包含重复键名与字段路径。任意重复键都会拒绝整个注册表：不发布依赖它的材质、CC 和 bumpNormal 配置，独立的非渲染器配置仍正常加载。该重复键检查当前仅适用于 `renderers.json`，并非所有 JSON 文件都具备此检查。
- 注册表文件缺失、JSON 语法错误、顶层结构错误、`renderers` 为空、条目/字段类型错误、未知字段或重复键都按同一规则拒绝整套注册表；修正后重新启动工具。

**在现有通用能力内新增渲染器的步骤：**

1. 在 `config/renderers.json` 添加渲染器条目（可只写 `{}`，按需设置 `short_name` / `alpha_is_luminance`）。
2. 在 `config/material/` 添加材质 JSON，`material.renderer` 使用该标识，并配置所需属性映射、`plugin` 与可选 `displacement`。
3. 按需在 `config/bumpNormal.json` 添加同名 `renderer` 段，在 `config/colorCorrection/` 添加 `<node_type>.json`（`renderer` 使用同一标识）。
4. 运行完整配置校验与测试。现有通道策略、CC 编解码/算法和 Maya `file` + `p2d` 纹理链可完全由 JSON 配置；若需要新的 Builder 普通属性策略、新 CC 算法/编码或渲染器自带纹理节点，仍需修改 Python 代码。

---

## 通用属性体系

所有渲染器的属性映射都以 `config/material/common.json` 定义的**通用属性名**为键。这是转换的中间格式：源配置把 Maya 属性翻译成通用名，目标配置再把通用名翻译回目标渲染器的 Maya 属性。

### 通用属性总表

| 分段 | 通用属性 |
|---|---|
| `base` | `baseColor`、`baseColorWeight`、`metallic`、`roughness` |
| `specular` | `specularWeight`、`specularColor`、`specularRoughness`、`specularAnisotropy`、`ior` |
| `transmission` | `transmissionWeight`、`transmissionColor` |
| `geometry` | `normal_bump`、`opacity`、`thinWalled` |
| `subsurface` | `subsurfaceWeight`、`subsurfaceColor`、`subsurfaceRadius`、`subsurfaceScale` |
| `coat` | `coatWeight`、`coatColor`、`coatRoughness`、`coatIor` |
| `fuzz` | `fuzzWeight`、`fuzzColor`、`fuzzRoughness` |
| `emission` | `emissionWeight`、`emissionColor` |
| `displacement`（专用块） | `displacementScale`、`displacementTexture` |

注意事项：

- `normal_bump`、`displacementScale`、`displacementTexture` 由专门的转换模块处理，主属性循环会跳过它们
- 新材质 JSON 的分段名和键名**必须与上表完全一致**——多出的键不会被识别，缺失的键视为不支持
- 颜色-权重配对关系定义在 `common.json` 的 `color_weight_pairs` 数组（如 `["baseColor", "baseColorWeight"]`），用于黑色自动归零等逻辑；只有新增通用属性时才需要修改它

---

## 第一步：材质映射 JSON

### 文件位置与命名

在 `config/material/` 目录下新建 JSON 文件。**文件名不参与程序识别**（程序以 `material.node_type` 作为主键），但强烈建议与 `node_type` 保持一致，便于维护。

> 唯一的保留名是 `common.json`，加载器会跳过它。

### `material` 元数据块

```json
{
  "material": {
    "node_type": "VRayMtl",
    "plugin": "vrayformaya",
    "prerequisites": { },
    "invert": { },
    "short_name": "vray",
    "uiPanel_display_name": "V-Ray",
    "renderer": "vray"
  }
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `node_type` | ✅ | Maya 节点类型名，**必须与实际类型精确一致（区分大小写）**。同时是整个配置体系的主键：转换目标选择、材质识别、Builder 下拉框都以此为准 |
| `renderer` | ✅ | 渲染器查找键：必须已在 `config/renderers.json` 注册且不能是 `native: true` 分组；未注册或原生分组均报 ERROR。用于在 `bumpNormal.json` / `colorCorrection/` 中查找对应段，并关联渲染器级 `short_name` 与 `alpha_is_luminance` 策略 |
| `uiPanel_display_name` | ✅ | UI 下拉框显示名称（缺省回落到 `node_type`） |
| `short_name` | 建议 | **材质级**转换后命名后缀：`{源材质名}_{short_name}`（缺省用 `"converted"`）。与 `renderers.json` 中的渲染器级节点缩写不同。现有约定：`aiStd` / `aiPBR` / `rsStd` / `rsPBR` / `rsStdMat` / `vray` |
| `plugin` | 建议 | 渲染器插件模块名（如 `mtoa` / `redshift4maya` / `vrayformaya`）。仅 Debug 校验使用：检测插件加载状态，未安装则该渲染器整组 SKIP，不会误报拼写错误 |
| `prerequisites` | 可选 | 材质级前置条件，见下文 |
| `builder_prerequisites` | 可选 | **仅 Builder 路径**使用的逐通道前置开关（如 V-Ray 的 `translucencyMode` = 6 启用新版 SSS），格式 `{通用属性名: {attribute, value}}`；转换（Convert）路径不受影响 |
| `output` | 可选 | 材质输出属性名，缺省 `outColor`。用于枚举 shadingEngine 与提交接线；`outColor` 是 Maya 通用属性，一般无需声明 |
| `invert` | 可选 | 材质级源属性反转声明，见下文 |

### 属性映射段

`material` 块之外的每个顶层对象都是一个属性映射段（`base` / `specular` / `transmission` / `geometry` / `subsurface` / `coat` / `fuzz` / `emission`）：

```json
"base": {
  "baseColor": "color",
  "baseColorWeight": "diffuseColorAmount",
  "metallic": "metalness",
  "roughness": "roughnessAmount"
}
```

- **键** = 通用属性名（见上文总表）
- **值** = 该材质节点上的真实 Maya 属性名
- **值为空字符串 `""`** 表示该渲染器不支持此属性，转换循环自动跳过（例如 VRayMtl 没有 `emissionWeight`）

也可以**整段省略**，效果等同该段所有属性写 `""`。

### prerequisites（前置条件）

某些渲染器的材质需要先打开开关或设置默认值，属性映射才有意义。支持两个层级：

**1. 材质级** — 放在 `material` 块内，每次向该材质转换时都会执行：

```json
"prerequisites": {
  "roughness_mode": {
    "attribute": "useRoughness",
    "value": 1
  },
  "reflection_color": {
    "attribute": "reflectionColor",
    "value": [1, 1, 1]
  }
}
```

**2. 属性级** — 放在属性映射段内，键为通用属性名；仅当该通用属性在主循环中被实际处理时执行：

```json
"base": {
  "baseColor": "diffuse_color",
  "metallic": "refl_metalness",
  "prerequisites": {
    "metallic": {
      "attribute": "refl_fresnel_mode",
      "value": 2
    }
  }
}
```

> 示例含义：RedshiftMaterial 只有在 `refl_fresnel_mode=2`（金属模式）下金属度才生效，因此把它挂到 `metallic` 属性上。

格式规则：

| 规则 | 说明 |
|---|---|
| 格式 | `{ "任意说明性键名": { "attribute": "...", "value": ... } }` |
| `value` 为数组 | 按 float3 多参数设置（广播到三个通道） |
| `attribute` 为空或 `value` 为 null | 记 DEBUG 并跳过 |
| 设置失败 | Convert 路径（材质级 / 属性级）：**关键失败**，整个材质计为失败并中止；Builder 路径（`builder_prerequisites`）：记入 `issues`，不中断构建 |

### `invert`（源属性反转）

某些源渲染器把 roughness 存成 glossiness（两者数值互为 `1 - x`），且是否如此由材质上的一个开关决定。`invert` 在**转换前**把指定通用属性的源值反转，使目标材质拿到正确的 roughness：

```json
"material": {
  "invert": {
    "specularRoughness": { "attribute": "useRoughness", "value": 0 },
    "coatRoughness":     { "attribute": "useRoughness", "value": 0 },
    "fuzzRoughness":     { "attribute": "useRoughness", "value": 0 }
  }
}
```

| 规则 | 说明 |
|---|---|
| 键 | 通用属性名（须在该材质的属性映射中有非空映射，否则忽略） |
| 值 | `true` 表示恒定反转；`{ "attribute": "...", "value": ... }` 表示仅当源材质该属性等于 `value` 时反转 |
| 数值 | 直接写 `1 - x` |
| 贴图/CC 连接 | 在连向目标插槽的边上串入 Maya `reverse` 节点，**不改动源链** |
| 节点命名 | `{目标材质}_{源属性名}_invert`（如 `wood_aiStd_reflectionGlossiness_invert`），取自源 glossiness 属性名以免被误读为"反转 roughness" |
| 开关读取失败 | 记 WARN，并按 glossiness（反转）保守处理 |

> 例：VRayMtl 的 `reflectionGlossiness` 在 `useRoughness=0` 时存的是 glossiness，因此声明 `specularRoughness` 在该条件下反转；`roughnessAmount`（`roughness`）是真实 roughness，不声明。

### `displacement` 块

```json
"displacement": {
  "node_type": "RedshiftDisplacement",
  "displacementScale": "scale",
  "displacementTexture": "texMap",
  "file_source": "outAlpha",
  "lyr_src": "outColor",
  "output": "out"
}
```

| 字段 | 默认值 | 说明 |
|---|---|---|
| `node_type` | `""` | 置换节点类型。**哨兵值语义**：`"displacementShader"` 表示"将贴图直接连接到 SG 的 `displacementShader`"，不创建新节点；其他类型名才会真正创建节点；留空表示该渲染器不支持置换 |
| `displacementScale` | `""` | 置换节点上的强度属性 |
| `displacementTexture` | `""` | 置换节点上接收贴图的输入属性 |
| `file_source` | `outAlpha` | file 节点直连置换节点时使用的输出属性（灰度图通常取 alpha） |
| `lyr_src` | `outAlpha` | Builder 全链路模式下 layeredTexture 输出到置换节点的连接属性。若置换输入接收颜色类型（如 Redshift `texMap`）应设为 `outColor` |
| `output` | `displacement` | 置换节点输出到着色引擎（SG）的属性名 |

现有参考：Arnold / V-Ray 使用原生 `displacementShader`（哨兵值路径），Redshift 使用 `RedshiftDisplacement` 真实节点。

### 完整模板

以下模板可直接复制修改，占位符用 `<...>` 标出：

```json
{
  "material": {
    "node_type": "<MayaNodeType>",
    "plugin": "<pluginModule>",
    "prerequisites": {
      "<descriptive_name>": {
        "attribute": "<mayaAttr>",
        "value": <scalar or [r, g, b]>
      }
    },
    "short_name": "<suffix>",
    "uiPanel_display_name": "<Display Name>",
    "renderer": "<rendererKey>"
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
    "normal_bump": "<bump input attr>",
    "opacity": "<attr>",
    "thinWalled": "<attr>"
  },
  "subsurface": {
    "subsurfaceWeight": "<attr>",
    "subsurfaceColor": "<attr>",
    "subsurfaceRadius": "<attr>",
    "subsurfaceScale": "<attr>"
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
    "node_type": "<NodeType or displacementShader>",
    "displacementScale": "<attr>",
    "displacementTexture": "<input attr>",
    "file_source": "outAlpha",
    "lyr_src": "<outAlpha or outColor>",
    "output": "<output attr>"
  }
}
```

### 真实示例节选

V-Ray 的 base/specular 段（注意属性名的差异与不支持项的处理方式）：

```json
"base": {
  "baseColor": "color",
  "baseColorWeight": "diffuseColorAmount",
  "metallic": "metalness",
  "roughness": "roughnessAmount"
},
"specular": {
  "specularWeight": "reflectionColorAmount",
  "specularColor": "reflectionColor",
  "specularRoughness": "reflectionGlossiness",
  "specularAnisotropy": "anisotropy",
  "ior": "refractionIOR"
}
```

---

## 第二步：`bumpNormal.json` 渲染器段

每个渲染器的 `bump` / `normal` 段使用**统一字段 schema**（按数据流方向排列）：

| 字段 | 说明 |
|---|---|
| `is_material_attribute` | `false` = 独立节点模式（maya/arnold/redshift）；`true` = 材质内嵌模式；不创建专用凹凸/法线节点（V-Ray） |
| `node_type` | 独立节点模式的节点类型；材质内嵌模式省略 |
| `input` | 接收上游贴图的输入属性 |
| `output` | 连向下游材质的输出属性；内嵌模式省略 |
| `scale` | 强度属性 |
| `is_normal` / `is_normal_value` | 可选，**必须成对出现**；模式开关属性及 normal 模式下的取值。`is_normal_value` 可为标量或数组（数组表示多个取值均为 normal 模式，写入时取第一个元素）。Maya `bumpInterp`：0=Bump、1=Tangent Space Normals、2=Object Space Normals（normal 段配置 `[1, 2]`）；Redshift `inputType`、V-Ray `bumpMapType`：0=bump / 1=Tangent Space Normal / 2=Object Space Normal（normal 段同样配置 `[1, 2]`） |
| `normal_space` | 可选 `{空间名: 开关值}` 映射（如 `{"tangent": 1, "object": 2}`）。转换时按**源法线空间**取值；源为 object 空间而目标无法表达时记入结果 `issues`，不静默降级。未声明表示目标只有切线空间（如 Arnold `aiNormalMap` 无空间开关）。声明的值必须属于该段 `is_normal_value` |
| `file_source` | 贴图节点的输出属性（默认 `outColor`） |
| `default_scale` | Builder 构建时设置的默认强度 |
| `path` | 仅 `normal.extra_nodes` 使用：节点**内嵌**贴图路径属性（如旧 `RedshiftNormalMap.tex0`）；非空表示该节点自带路径、无上游连接 |

### 三种模式判别

| 模式 | 代表渲染器 | 判别方式 |
|---|---|---|
| 独立节点、不同类型 | Arnold（`aiBump2d` / `aiNormalMap`） | 节点类型直接决定 bump 或 normal |
| 共享类型 | Maya（`bump2d`）、Redshift（`RedshiftBumpMap`） | 同一节点类型，靠 `is_normal` 开关属性取值区分 |
| 材质内嵌 | V-Ray（`bumpMap` + `bumpMult` + `bumpMapType`） | `is_material_attribute: true`，无独立节点，直接读写材质属性 |

### 编写示例

Redshift 段（共享类型，bump 与 normal 是同一节点类型，仅 `is_normal_value` 不同）：

```json
"redshift": {
  "bump": {
    "is_material_attribute": false,
    "node_type": "RedshiftBumpMap",
    "input": "input",
    "output": "out",
    "scale": "scale",
    "is_normal": "inputType",
    "is_normal_value": 0,
    "file_source": "outColor",
    "default_scale": 0.1
  },
  "normal": {
    "is_material_attribute": false,
    "node_type": "RedshiftBumpMap",
    "input": "input",
    "output": "out",
    "scale": "scale",
    "is_normal": "inputType",
    "is_normal_value": [1, 2],
    "file_source": "outColor",
    "default_scale": 1.0,
    "extra_nodes": [
      {
        "node_type": "RedshiftNormalMap",
        "path": "tex0",
        "output": "outDisplacementVector",
        "scale": "scale"
      }
    ]
  }
}
```

### 注意事项

- 文件顶部的 `common` 段仅作缺失字段的默认值兜底，建议新渲染器段写出全部字段，不要依赖兜底
- **禁止添加无消费方的自定义字段**——字段必须被转换/构建代码消费（校验器只查属性拼写，不查字段是否被使用）
- 未添加渲染器段时，涉及该渲染器的凹凸/法线转换整体跳过（源状态保留）
- `maya` 段同样重要：跨渲染器场景中连接到任意材质上的 Maya 原生 bump 节点也要靠它识别
- `normal.extra_nodes` 声明**共享 normal 模式的额外节点类型**（如旧 `RedshiftNormalMap`）：这类节点把贴图路径内嵌在 `path` 属性里，转换时补建 `file` 节点（复用已有 `place2dTexture`，否则新建 `p2d_{节点名}`，file 命名 `tex_{节点名}`）后走通用链路；`file_source` 继承 normal 段，不搬运 `repeats`/`wrap`/`uvSet`/`flipY`/`unbiasedNormalMap`，也不设色彩空间；`path` 为空时按跳过处理

---

<a id="cc-node-config"></a>

## 第三步：颜色校正节点

### 新增或扩展 CC 节点配置

1. **先确认节点。** 在 Maya 加载插件，创建一个 CC，记录插件名、大小写准确的节点类型、颜色输入和输出插槽、模式开关及参数的真实属性名、类型、默认值和硬范围。面板上的名称可能与属性名不同。
2. **创建节点文件。** 在 [colorCorrection 目录](../config/colorCorrection/) 下按节点类型创建 `<node_type>.json`。`renderer` 要与材质 JSON 一致。同一渲染器的多个材质共用一种 CC 时，只需一份节点文件。
3. **指定转换方向。** 源端按节点类型识别，目标端和 Builder 按渲染器查找唯一的 `default_target: true`。给已有渲染器增加另一种源节点时设为 `false`。同一节点的多个模式写入同一个文件，用互斥的 `when` 条件区分。只把允许写入的模式按优先级列入 `target_modes`。

**范围。** 在已注册渲染器下，新增或扩展 CC 节点只需在 [colorCorrection 目录](../config/colorCorrection/) 添加或修改 `<node_type>.json`，无需修改 Python 代码；新增渲染器先按上文注册 `renderers.json` 并添加对应材质配置，现有 CC 映射能力内同样无需改 Python。若需要新的 CC 编码或算法，则仍需扩展 Python 与测试。新增 CC 节点配置与新增完整渲染器支持不同。

下面用虚构的 `ExampleColorCorrect.json` 演示最小配置。假设 `level` 是以 1 为中性值的标量倍率，读到 2 时通用 `gain` 为 (2, 2, 2)。实际接入时替换示例名称。真实节点可对照 [Arnold](../config/colorCorrection/aiColorCorrect.json) 和[多模式 V-Ray](../config/colorCorrection/VRayColorCorrection.json)。

```json
{
  "node_type": "ExampleColorCorrect",
  "renderer": "example",
  "plugin": "examplePlugin",
  "default_target": true,
  "input": "inputColor",
  "output": "outColor",
  "target_modes": ["default"],
  "modes": [
    {
      "id": "default",
      "when": [],
      "params": [
        {
          "parameter": "gain",
          "attribute": "level",
          "encoding": "broadcast_float"
        }
      ]
    }
  ]
}
```

每条映射的 `encoding` 唯一决定原生 Maya 属性类型与通用参数类型（见下表）。不要在参数映射或 `derived` 输出上写 `type`（出现即按未知字段拒绝）。`common.json` 的参数项保留 `type`、`neutral`、`combine`；通用 Hue 周期固定为 360°，不在 `common.json` 声明。字段集合固定：下表中未列出的字段一律报 ERROR；节点文件名必须等于 `<node_type>.json`。

**顶层配置字段（`<node_type>.json`）**

| 字段 | 必填 | 说明 |
|---|---|---|
| `node_type` | 是 | 非空 Maya 节点类型名（区分大小写），必须与文件名 `<node_type>.json` 一致；全目录不可重复。 |
| `renderer` | 是 | 非空字符串，必须已在 `renderers.json` 注册并与材质 JSON 的 `renderer` 一致；完整 Config Validation 检查其已注册，且非原生分组必须存在对应材质配置（`native: true` 分组除外）。 |
| `plugin` | 是 | 非空插件模块名；Config Validation 据此检测插件加载状态，加载失败整组 SKIP。 |
| `default_target` | 是 | 布尔值；每个 `renderer` 恰好一个 `true`，作为转换目标与 Builder 的默认目标；其他源节点设为 `false`。`true` 时 `target_modes` 至少一项。 |
| `input` / `output` | 是 | 非空的 CC 输入属性名 / 输出属性名。 |
| `target_modes` | 是 | 目标模式 id 数组，按优先级排序；不可重复，必须引用已声明且非 unsupported 的模式；`default_target: true` 时非空。 |
| `modes` | 是 | 模式数组，`id` 文件内唯一；见下。 |

**`common.json`（必需）通用参数定义（顶层 `parameters` 对象必填，且仅允许该顶层字段）**

| 字段 | 必填 | 说明 |
|---|---|---|
| `parameters.<name>` | 是 | 通用参数名非空；节点映射的 `parameter` 必须引用这里声明的参数。 |
| `type` | 是 | `rgb` 或 `float`。 |
| `neutral` | 是 | `rgb` 为三个有限数；`float` 为有限数；仅 `contrast_pivot` 允许 `null`（无统一中性值）。 |
| `combine` | 是 | `rgb` 用 `multiply` 或 `add`；`float` 用 `single`。 |

当前内置参数为 [common.json](../config/colorCorrection/common.json) 中的七个通用参数（`gain`、`offset`、`gamma`、`contrast`、`contrast_pivot`、`saturation`、`hue`）。新增通用参数前须确认编解码、映射、校验和测试支持，不能仅靠新增 JSON 自动获得新算法。通用 Hue 周期固定 360°。

**`modes[]` 与 `when`**

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 非空模式 id，文件内唯一。 |
| `when` | 是 | 条件数组；每项为对象，含必填的 `attribute`（非空开关属性名）和必填的 `value`（布尔或有限数）。同一模式内同一属性不可重复/冲突；不同模式的 `when` 必须互斥（不可同时匹配同一组开关值）。 |
| `unsupported_reason` | 否 | 非空字符串；标记该模式不支持，不可列入 `target_modes`；作为源匹配到时记 `unsupported_mode` WARN 并视为源模式未知。 |
| `params` | 是 | 参数映射数组，见下。 |

**`params[]` 映射字段**

| 字段 | 必填 | 说明 / 默认值 / 适用条件 |
|---|---|---|
| `parameter` | 是 | 通用参数名，必须在 `common.json` 声明。 |
| `attribute` | 是 | 原生 CC 属性名（非空）。 |
| `encoding` | 是 | 编码类型；决定原生属性与通用参数类型，必须与通用参数类型匹配。见下。 |
| `algorithm` | 条件必填 | 仅适用于 `contrast` / `saturation` / `hue`，对这三类参数必填，其他参数禁止声明：`contrast` 允许 `linear`、`power`；`saturation` 允许 `hsv_scale`、`midpoint_scale`、`unknown`；`hue` 允许 `hsv_rotation`、`unknown`。`unknown` 和 `power` 属于不可写映射（`power` 为近似规则），只能检测/报告；算法族须源/目标一致才能写入。 |
| `fixed_pivot` | 否 | 仅 `contrast` 且 `algorithm: linear` 可用，有限数；线性对比度模式必须在 `fixed_pivot` 与该模式内的 `contrast_pivot` 映射中恰好声明一个。 |
| `range` | 否 | `[min, max]` 两元素数组，端点可为 `null` 或有限数，且 min ≤ max；声明该原生属性的可编码硬范围，在编码与目标回读时校验，Config Validation 还会核对不超出 Maya 属性实际硬范围。 |
| `period` | 条件必填 | 仅 `hue_degrees` 必填，有限数且 > 0：原生属性每 360° 一圈的单位数；其他编码禁止声明。 |
| `center` | 条件必填 | 仅 `hue_degrees` 必填，有限数：中性原始值；其他编码禁止声明。 |
| `writable` | 否 | 布尔值，默认 `true`；`false` 表示仅检测/报告：源非中性值记 WARN 且不进入通用参数，目标侧永不写入该映射。 |
| `accepts` | 否 | 支持值域/组合守卫对象，至少包含 `range`、`values`、`requires` 之一；键与语义见下。 |
| `derived` | 否 | 非空派生输出数组；每项仅允许 `parameter`/`attribute`/`encoding`/`range`/`value`，不可写 `type`；见下。带 `derived` 的映射在源侧跳过，仅在目标编码时使用。 |
| `target_only` | 否 | 布尔值，默认 `false`；`true` 时源侧完全跳过（不读取、不推理），仅在目标编码时使用（如 V-Ray Advanced Contrast 不会被误读为源 Gamma）。 |

`accepts`：

| 字段 | 说明 |
|---|---|
| `range` | 与映射原生 `range` 相同的两元素格式与数值校验，但按解码后的通用值判断；超出支持范围记 `out_of_scope`。此支持范围守卫与原生原始值 `range`、Maya 属性硬范围相互独立。 |
| `values` | 非空有限数数组；不在允许值中（float32 容差）记 `out_of_scope`。 |
| `requires` | `{参数名: [允许值, ...]}` 对象；参数名须在 `common.json` 声明，允许值为非空有限数数组；组合不满足记 `unsupported_combination`。 |

`accepts` 源侧不满足时参数记 WARN 并从通用参数移除；目标规划不满足时记 WARN 且不写该参数，同时影响该模式的可表示参数统计与模式选择；其他可表示参数与接线继续。`contrast` 与 `contrast_pivot` 同样适用上述三种守卫，且检查对象为解码后的通用值。`contrast` 为中性值时保持中性处理，不校验 pivot，也不产生孤立的 pivot 写入或警告；非中性时，动态 `contrast_pivot` 守卫失败会报告 `contrast_pivot` 问题并阻止 `contrast` 写入，`contrast` 守卫失败会同时移除关联的 `contrast_pivot`，不留下孤立 pivot。`fixed_pivot` 映射使用声明的常量 pivot，不要求也不校验动态 pivot 映射。目标侧守卫失败按实际失败参数（`contrast` 或 `contrast_pivot`）报告，不重复报告关联失败。`accepts.requires` 引用明确失败的源参数时记 `unsupported_combination`，不会把已失败参数当作中性值；明确为中性的参数，以及源模式未声明但存在契约中性值的参数，仍按该中性值参与校验，而无中性值且缺失的参数不满足依赖。同一个通用 `gain` 或 `offset` 对应多个原生源属性且仅部分贡献失败时，有效合并结果仍可写入，但该参数作为 `requires` 依赖时视为不可用。结果不随映射声明顺序改变。完整状态规则见[参数可用性](CONVERSION_SPEC_zh.md#cc-parameter-availability)。

`derived[]`（数组非空，每项为对象；`encoding` 必填，取值为 `constant` 或 `power`）。`attribute` 对两种编码均必填，为非空字符串（目标 CC 节点上的原生属性名），同一 `derived` 数组内不可重复；`range` 选填，声明时按范围校验（并与 Maya 硬范围核对）。

| `encoding` | 必填字段 | 行为 |
|---|---|---|
| `constant` | `value`（有限数）；禁止 `parameter` | 写入常量。 |
| `power` | `parameter`（已在 `common.json` 声明的通用参数名）；禁止 `value` | 计算 `parameter 的通用值 ** 所属映射的通用值`（如 Gamma 组合的 `adv_brightness = gain ** gamma`）。 |

`encoding` 可选类型：

| `encoding` | 原生 Maya 类型 | 通用参数类型 | 解码 / 编码 |
|---|---|---|---|
| `identity_rgb` | `float3` / `double3` | `rgb` | 逐分量直接映射。 |
| `broadcast_float` | `float` / `double` | `rgb` | 标量广播为 `(v, v, v)`；编码要求 RGB 三分量一致。 |
| `pow2_stops` | `float` / `double` | `rgb` | 曝光档数：`gain = 2 ** stops`；`stops = log2(gain)`；要求均匀 RGB 且增益 > 0。 |
| `identity_float` | `float` / `double` | `float` | 标量直接映射。 |
| `plus_one_float` | `float` / `double` | `float` | `通用值 = raw + 1`；`raw = 通用值 - 1`（如 V-Ray saturation）。 |
| `scale2_float` | `float` / `double` | `float` | `通用值 = raw × 2`；`raw = 通用值 / 2`（如 Redshift contrast）。 |
| `hue_degrees` | `float` / `double` | `float` | 仅 `parameter: "hue"`；`度 = (raw - center) × 360 / period`；编码按 `period`/`center` 换算并在 `range` 内选择最接近 `center` 的周期代表值；必须声明 `period`/`center`。 |

**选择映射。** 优先复用 [common.json](../config/colorCorrection/common.json) 的七个通用参数。先用灰阶和彩色输入区分乘法、加法和曝光档数，再决定映射到 `gain` 还是 `offset`。只要现有算法能够表达，添加节点 JSON 即可。未验证的已知参数用 `writable: false` 保留检测，非中性值会进入 `issues`。未声明的参数不会自动上报。新算法需要先扩展通用编码、解码、配置校验和测试，再启用写入。不要在 Python 中按渲染器名称分支。

**独立校验（仅 CC 目录）**。在仓库根目录执行以下命令。没有报错且退出码为 0 表示 `config/colorCorrection/` 通过结构校验。该命令调用 `validate_color_correction_files`，只检查 CC 目录的存在性、`common.json`、节点字段、编码与通用参数类型匹配、算法、范围、`accepts`、`derived`、`target_modes` 和每渲染器唯一 `default_target`；不检查 `renderers.json` 成员、材质与 CC 的渲染器交叉引用、`bumpNormal.json` 或 Maya 实际节点属性/硬范围。单个文件出错会使整套 CC 配置无法加载（`ConfigLoader` 记录 ERROR 并清空 CC 配置，见[转换规格](CONVERSION_SPEC_zh.md#cc-missing-config)）。

```shell
python -B -c "from material_convert.core.config.schema import validate_color_correction_files as check; errors = check(); print(*errors, sep='\n'); raise SystemExit(bool(errors))"
```

**完整校验。** 重新启动工具，在 Maya 的 **Log → Config Validation** 核对实际插槽。它先执行完整离线校验（`renderers.json` 注册表与渲染器成员/交叉引用、材质配置、`bumpNormal.json`、CC 配置，包括非原生 CC/bumpNormal 段必须有对应材质配置），再创建临时节点核对插件、`node_type`、属性拼写/类型/枚举/硬范围。插件未加载成功时显示 SKIP，仍需在装好插件的环境复测。分别把新节点用作源和默认目标，检查模式、参数回读、SG 接线和 Builder 的完整链。用相同 ACEScg 输入对比直通、中性和非中性线性 EXR，按[转换规格第 3 节](CONVERSION_SPEC_zh.md#cc)验收，实验结论写入[颜色校正转换验证报告](CC_VERIFICATION_zh.md)。

## 验证流程

### 1. 手动验证 node_type

Maya 节点类型名区分大小写，添加前必须验证：

```python
import maya.cmds as cmds
n = cmds.shadingNode("YourMaterialType", asShader=True)   # 若警告 Unrecognized node type 则名字有误
cmds.delete(n)                             # 验证后立即删除
```

### 2. Debug 配置校验（推荐）

打开 Log 标签页运行 **Config Validation**：校验器会在 Maya 中创建临时节点，逐一核对每个 JSON 的 `node_type` 和所有映射属性（含 prerequisites、invert 与 displacement）的真实拼写，结束后清理临时节点。

- 插件未安装/无法加载 → 该渲染器整组标记 SKIP 并跳过，**不会误报为拼写错误**
- 结果进入统一日志流，可按级别/来源过滤

### 3. 功能回归

纯 Python 测试无需 Maya：

```
python -m pytest tests/ -v
```

Maya 集成测试（本地，真实节点/插件，覆盖交叉转换矩阵）：

```
mayapy -m unittest discover -s tests/mayapy -t tests -v
```

最后可在 Maya 中重新加载工具，做一次双向转换实测（含凹凸、CC、置换链路的材质最有代表性）。

---

## 边界与注意事项

### Builder 自动收录与限制

- 新材质 JSON 会**自动出现在 Material Builder / Batch Builder 的下拉框中**，无需注册
- 但 Builder 只支持已实现的通道策略：`color` / `float` / `roughness` / `normal_bump` / `displacement`。新增"普通属性"仍需扩展 Python 建链函数，不能仅靠 JSON
- 颜色通道的权重属性由 `common.json` 的 `color_weight_pairs` 推导，无需额外配置
- 两个 Builder 面板的 `Use Full Builder Pipeline` 开关**只作用于 `specularRoughness`**（走 colorCorrect + layeredTexture + ramp）；`metallic` / `opacity` 恒为直连。完整链 ramp 的停靠点由 `config/builder_naming.json` 的 `ramp_stops`（缺省黑→白）提供
- Builder 专用的逐通道开关写在 `material.builder_prerequisites`（如 V-Ray `translucencyMode` = 6 启用新版 SSS），不要硬编码进 Python

### colorSpace 自动扩展

Colorspace 标签页自动匹配（Channel Driver）使用的属性关键词会根据所有材质 JSON 的属性映射**动态扩展**，新渲染器无需手动维护 `config/colorSpace.json`。

### 命名后缀约定

节点命名缩写来自 `config/renderers.json` 各渲染器条目的 `short_name`（缺失时回退 renderer ID）：

```
arnold → ai    redshift → rs    vray → vray（默认）    maya → maya（默认）
```

例如凹凸节点命名 `{源节点}_{short}{Bump|Nrm}`、CC 节点 `{源CC}_{short}`、置换节点 `{源材质}_{short}Disp`。这些由 `renderer` 对应的注册表条目驱动，无需改 Python；`material.short_name` 只决定转换后材质节点名称后缀，不参与这些节点命名。

### 其他规则

- 所有节点创建走 `cmds.shadingNode(asShader=True/asUtility=True)`，保证 Hypershade 注册——这是代码行为，编写 JSON 时无需关心，但排查"Hypershade 里看不到新节点"问题时要知道这一点
- 转换后的旧节点永不删除，仅从 shadingEngine 断开

---

## Checklist

- [ ] `config/renderers.json` 已注册所用渲染器（新渲染器先添加条目，可按需设置 `short_name` / `alpha_is_luminance`；已注册未使用不报错）
- [ ] 新增渲染器时仅在现有通用转换能力内可只改 JSON；若涉及新 Builder 通道策略、CC 编解码/算法或渲染器自带纹理节点，已扩展 Python 与测试
- [ ] `config/material/<NodeType>.json`：`material` 块含 `node_type` / `renderer`（已注册且非 `native` 分组）/ `uiPanel_display_name`
- [ ] 属性段的键与通用属性总表完全一致；不支持项写 `""` 或整段省略
- [ ] 需要开关/默认值的属性已配置 prerequisites（材质级或属性级）
- [ ] 源属性若为 glossiness（数值与 roughness 相反），已在 `material.invert` 声明（含开关条件）
- [ ] `displacement` 块已按哨兵值语义正确填写（或确认不支持）
- [ ] `bumpNormal.json` 已添加同名 `renderer` 段（bump + normal），三种模式判别正确
- [ ] CC 节点文件名匹配类型，渲染器有唯一默认目标；已注册渲染器下新增 CC 节点配置不需要改 Python（全新渲染器也只需注册表与 JSON；新 CC 算法除外）
- [ ] 已分别测试源模式和目标模式，确认未支持的非中性参数会进入 `issues`，并记录线性 EXR 最大通道误差（≤ 0.05）。
- [ ] 运行 Log 标签页 Config Validation：无 ERROR/WARN（插件未装时整组 SKIP 属正常）
- [ ] `python -m pytest tests/ -v` 通过
- [ ] 本地 `mayapy -m unittest discover -s tests/mayapy -t tests -v` 通过（新材质类型自动纳入交叉转换矩阵）
- [ ] Maya 内实测一次双向转换（覆盖凹凸/CC/置换链路）

---

## 常见问题排查

| 症状 | 根因 |
|---|---|
| 转换没有任何反应 | `material.node_type` 与 Maya 实际类型名不一致（大小写敏感） |
| 下拉框里找不到新材质 | JSON 解析失败（查看日志中的 ConfigLoader ERROR）；文件不在 `config/material/`；`renderer` 未在 `renderers.json` 注册、拼写错误或使用 `native` 分组；或 `renderers.json` 缺失/损坏 |
| 某些属性转过去全是空的 | 属性值为 `""`（视为不支持）；或键名与通用属性总表不一致 |
| 凹凸/法线没有被转换 | `bumpNormal.json` 缺少该渲染器的段、`renderer` 键与材质 JSON 不一致，或该非原生段没有对应材质配置（加载器/校验报 ERROR） |
| CC 链没有转换，或目标属性未接线 | 整个 `colorCorrection/` 目录缺失或校验失败（整目录不发布，按普通连接传递上游插槽）；源 CC 未被识别（节点类型不在配置/已加载配置中）；或源 CC 已识别但目标渲染器没有 CC 配置（直连时原始输入直连；仅常量输入报 critical；间接链记 `unsupported` 且不接线，见[转换规格](CONVERSION_SPEC_zh.md#cc-missing-config)） |
| Debug 校验报某属性不存在 | 映射的 Maya 属性名拼写错误；若整组 SKIP 则是插件未安装（正常忽略） |
| hue 转换结果偏差 | `period` / `center` / `range` 与该渲染器实际量纲或硬范围不符 |
| 置换没有创建节点 | `node_type` 写的是哨兵值 `displacementShader`（预期直连 SG）；或 `displacementTexture` 为空（视为不支持置换） |
