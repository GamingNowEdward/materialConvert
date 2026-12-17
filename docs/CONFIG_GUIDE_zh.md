# 渲染器 JSON 配置编写指南

**简体中文** | [English](CONFIG_GUIDE.md)

## 概述

本工具的**属性映射采用配置驱动**：所有渲染器属性映射全部定义在 `config/` 目录的 JSON 文件中，Python 代码中零硬编码属性名（转换行为本身由代码实现）。新增渲染器材质支持 = **添加 JSON 文件，不需要修改任何业务代码**。

**数据流：**

```
源材质属性 → [源 JSON 配置] → 通用格式 → [目标 JSON 配置] → 目标材质属性
```

### 涉及的三个文件

| 文件 | 必要性 | 作用 | 缺失时的行为 |
|---|---|---|---|
| `config/material/<NodeType>.json` | **必选** | 材质节点元数据 + 属性映射 + 置换配置 | 工具完全不认识该材质 |
| `config/bumpNormal.json` | 强烈推荐 | 凹凸/法线节点映射（源按节点类型，目标按 `renderer`） | 转换时跳过凹凸/法线处理 |
| `config/colorCorrection/` | 强烈推荐 | 颜色校正（CC）节点映射（源按节点类型，目标按 `renderer`） | CC 链不转换，贴图直接连到目标属性 |

> `renderer` 键是三份配置之间的关联纽带：材质 JSON 中声明的 `renderer` 值（如 `"vray"`）会被用于在 `bumpNormal.json` 和 `colorCorrection/` 中查找对应配置。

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
| `renderer` | ✅ | 渲染器查找键。内置取值为 `"arnold"`、`"redshift"`、`"vray"`；也允许自定义键。用于在 `bumpNormal.json` / `colorCorrection/` 中查找对应段，以及 Alpha Is Luminance 等按渲染器的特殊逻辑 |
| `uiPanel_display_name` | ✅ | UI 下拉框显示名称（缺省回落到 `node_type`） |
| `short_name` | 建议 | 转换后新材质的命名后缀：`{源材质名}_{short_name}`（缺省用 `"converted"`）。现有约定：`aiStd` / `aiPBR` / `rsStd` / `rsPBR` / `rsStdMat` / `vray` |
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

<a id="cc-setup"></a>

## 第三步：颜色校正节点

### 新增渲染器的 CC 节点

1. **先确认节点。** 在 Maya 加载插件，创建一个 CC，记录插件名、大小写准确的节点类型、颜色输入和输出插槽、模式开关及参数的真实属性名、类型、默认值和硬范围。面板上的名称可能与属性名不同。
2. **创建节点文件。** 在 [colorCorrection 目录](../config/colorCorrection/) 下按节点类型创建 `<node_type>.json`。`renderer` 要与材质 JSON 一致。同一渲染器的多个材质共用一种 CC 时，只需一份节点文件。
3. **指定转换方向。** 源端按节点类型识别，目标端和 Builder 按渲染器查找唯一的 `default_target: true`。给已有渲染器增加另一种源节点时设为 `false`。同一节点的多个模式写入同一个文件，用互斥的 `when` 条件区分。只把允许写入的模式按优先级列入 `target_modes`。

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

每条映射的 `encoding` 唯一决定原生 Maya 属性类型与通用参数类型（例如 `broadcast_float` 读取标量原生属性并转为 RGB `gain`）。不要在参数映射或 `derived` 输出上写 `type`；加载器会按编码推导原生类型供 Config Validation 核对，旧字段必须删除。`common.json` 的参数项保留 `type`、`neutral`、`combine`；通用 Hue 周期固定为 360°，不再在这里声明。各节点的 Hue 映射仍各自声明 `period` 与 `center`。

**选择映射。** 优先复用 [common.json](../config/colorCorrection/common.json) 的七个通用参数。先用灰阶和彩色输入区分乘法、加法和曝光档数，再决定映射到 `gain` 还是 `offset`。只要现有算法能够表达，添加节点 JSON 即可。未验证的已知参数用 `writable: false` 保留检测，非中性值会进入 `issues`。未声明的参数不会自动上报。新算法需要先扩展通用编码、解码、配置校验和测试，再启用写入。不要在 Python 中按渲染器名称分支。

**验证新节点。** 在仓库根目录执行以下命令。没有报错且退出码为 0 表示 CC 目录通过结构校验。单个文件出错会使整套 CC 配置无法加载。

```shell
python -B -c "from material_convert.core.config.schema import validate_color_correction_files as check; errors = check(); print(*errors, sep='\n'); raise SystemExit(bool(errors))"
```

重新启动工具，在 Maya 的 **Log → Config Validation** 核对实际插槽。插件未加载成功时显示 SKIP，仍需在装好插件的环境复测。分别把新节点用作源和默认目标，检查模式、参数回读、SG 接线和 Builder 的完整链。用相同 ACEScg 输入对比直通、中性和非中性线性 EXR，按[转换规格第 3 节](CONVERSION_SPEC_zh.md#cc)验收，实验结论写入文档。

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

代码内部使用固定缩写映射为新节点命名：

```
arnold → ai    redshift → rs    vray → vray
```

例如凹凸节点命名 `{源节点}_{short}{Bump|Nrm}`、CC 节点 `{源CC}_{short}`、置换节点 `{源材质}_{short}Disp`。这些由 `renderer` 键驱动，无需配置。

### 其他规则

- 所有节点创建走 `cmds.shadingNode(asShader=True/asUtility=True)`，保证 Hypershade 注册——这是代码行为，编写 JSON 时无需关心，但排查"Hypershade 里看不到新节点"问题时要知道这一点
- 转换后的旧节点永不删除，仅从 shadingEngine 断开

---

## Checklist

新增一个渲染器材质类型的完整清单：

- [ ] 已用 `cmds.shadingNode` 验证 Maya 实际节点类型名（区分大小写）
- [ ] `config/material/<NodeType>.json`：`material` 块含 `node_type` / `renderer`（内置：arnold/redshift/vray）/ `uiPanel_display_name`
- [ ] 属性段的键与通用属性总表完全一致；不支持项写 `""` 或整段省略
- [ ] 需要开关/默认值的属性已配置 prerequisites（材质级或属性级）
- [ ] 源属性若为 glossiness（数值与 roughness 相反），已在 `material.invert` 声明（含开关条件）
- [ ] `displacement` 块已按哨兵值语义正确填写（或确认不支持）
- [ ] `bumpNormal.json` 已添加同名 `renderer` 段（bump + normal），三种模式判别正确
- [ ] CC 节点文件名匹配类型，渲染器有唯一默认目标。
- [ ] 已分别测试源模式和目标模式，确认未支持的非中性参数会进入 `issues`，并记录线性 EXR 最大通道误差（≤ 0.05）。
- [ ] 运行 Log 标签页 Config Validation：无 ERROR/WARN（插件未装时整组 SKIP 属正常）
- [ ] `python -m pytest tests/ -v` 通过
- [ ] 本地 `mayapy -m unittest discover -s tests/mayapy -t tests -v` 通过（新渲染器自动纳入交叉转换矩阵）
- [ ] Maya 内实测一次双向转换（覆盖凹凸/CC/置换链路）

---

## 常见问题排查

| 症状 | 根因 |
|---|---|
| 转换没有任何反应 | `material.node_type` 与 Maya 实际类型名不一致（大小写敏感） |
| 下拉框里找不到新材质 | JSON 解析失败（查看日志中的 ConfigLoader ERROR）；或文件不在 `config/material/` 下 |
| 某些属性转过去全是空的 | 属性值为 `""`（视为不支持）；或键名与通用属性总表不一致 |
| 凹凸/法线没有被转换 | `bumpNormal.json` 缺少该渲染器的段，或 `renderer` 键与材质 JSON 中声明的不一致 |
| CC 链没有转换、贴图直连了 | 目标渲染器在 `colorCorrection/` 中无配置（属预期降级行为），或 `node_type` 为空 |
| Debug 校验报某属性不存在 | 映射的 Maya 属性名拼写错误；若整组 SKIP 则是插件未安装（正常忽略） |
| hue 转换结果偏差 | `period` / `center` / `range` 与该渲染器实际量纲或硬范围不符 |
| 置换没有创建节点 | `node_type` 写的是哨兵值 `displacementShader`（预期直连 SG）；或 `displacementTexture` 为空（视为不支持置换） |
