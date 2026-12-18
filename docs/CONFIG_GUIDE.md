# Renderer JSON Authoring Guide

**English** | [简体中文](CONFIG_GUIDE_zh.md)

## Overview

The tool's **attribute mapping is config-driven**: all renderer attribute mappings are defined in JSON files under `config/`, with no hardcoded attribute names in Python business code (conversion behavior itself is implemented in code). Config-driven mappings are the architecture goal: under the currently supported renderers (`arnold` / `redshift` / `vray`), adding a material type means adding JSON under `config/material/` without changing business code. **Current limitation:** adding a brand-new renderer still requires updating the validation code such as `VALID_RENDERERS` in `material_convert/core/config/schema.py` (`bumpNormal.json` validation also allows `maya`). Adding a CC node configuration is a separate concept from adding full renderer support.

**Data flow:**

```
Source material attributes → [Source JSON config] → Universal format → [Target JSON config] → Target material attributes
```

### The Three Files Involved

| File | Required | Purpose | Behavior When Missing |
|---|---|---|---|
| `config/material/<NodeType>.json` | **Required** | Material node metadata + attribute mapping + displacement config | The tool does not recognize the material at all |
| `config/bumpNormal.json` | Strongly recommended | Bump/normal node mappings (source by node type, target by `renderer`) | Bump/normal conversion is skipped |
| `config/colorCorrection/` | Strongly recommended | Color correction (CC) node mapping (source by node type, target by `renderer`) | The loader logs ERROR and does not load the whole directory; no CC node is recognized, and upstream plugs pass through as ordinary connections to the target material attribute; see [conversion spec](CONVERSION_SPEC.md#cc-missing-config) |

> The `renderer` key is the link between the three configs: the value declared in the material JSON (e.g. `"vray"`) is used to look up the matching configuration in `bumpNormal.json` and `colorCorrection/`.

---

## The Universal Attribute System

All renderer attribute mappings use the **universal attribute names** defined in `config/material/common.json` as keys. This is the intermediate format of conversion: the source config translates Maya attributes into universal names, and the target config translates them back into the target renderer's Maya attributes.

### Universal Attribute Table

| Section | Universal Attributes |
|---|---|
| `base` | `baseColor`, `baseColorWeight`, `metallic`, `roughness` |
| `specular` | `specularWeight`, `specularColor`, `specularRoughness`, `specularAnisotropy`, `ior` |
| `transmission` | `transmissionWeight`, `transmissionColor` |
| `geometry` | `normal_bump`, `opacity`, `thinWalled` |
| `subsurface` | `subsurfaceWeight`, `subsurfaceColor`, `subsurfaceRadius`, `subsurfaceScale` |
| `coat` | `coatWeight`, `coatColor`, `coatRoughness`, `coatIor` |
| `fuzz` | `fuzzWeight`, `fuzzColor`, `fuzzRoughness` |
| `emission` | `emissionWeight`, `emissionColor` |
| `displacement` (dedicated block) | `displacementScale`, `displacementTexture` |

Notes:

- `normal_bump`, `displacementScale`, and `displacementTexture` are handled by dedicated conversion modules; the main attribute loop skips them
- Section names and keys in a new material JSON **must match the table above exactly** — extra keys are ignored, missing keys count as unsupported
- Color-weight pairings live in the `color_weight_pairs` array of `common.json` (e.g. `["baseColor", "baseColorWeight"]`) for logic such as black-color auto-zeroing; only modify it when introducing new universal attributes

---

## Step 1: Material Mapping JSON

### File Location and Naming

Create a new JSON file under `config/material/`. **The file name is not used for identification** (the program keys configs by `material.node_type`), but keeping it identical to `node_type` is strongly recommended for maintainability.

> The only reserved name is `common.json`, which the loader skips.

### The `material` Metadata Block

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

| Field | Required | Description |
|---|---|---|
| `node_type` | ✅ | Maya node type name, **must exactly match the real type (case-sensitive)**. It is also the primary key of the whole config system: conversion target selection, material identification, and the Builder dropdown all rely on it |
| `renderer` | ✅ | Renderer lookup key. Currently supported values are `"arnold"`, `"redshift"`, and `"vray"` (enforced by `VALID_RENDERERS` in `schema.py`; a custom value is an ERROR). Looks up sections in `bumpNormal.json` / `colorCorrection/` and drives per-renderer logic such as Alpha Is Luminance. Adding a brand-new renderer currently requires updating the validation whitelist and related code first; adding a CC node configuration is not the same as adding a renderer |
| `uiPanel_display_name` | ✅ | Display name in UI dropdowns (falls back to `node_type` if absent) |
| `short_name` | Recommended | Naming suffix for converted materials: `{source_material}_{short_name}` (defaults to `"converted"`). Existing conventions: `aiStd` / `aiPBR` / `rsStd` / `rsPBR` / `rsStdMat` / `vray` |
| `plugin` | Recommended | Renderer plugin module name (e.g. `mtoa` / `redshift4maya` / `vrayformaya`). Used only by Debug validation: checks plugin load state; if not installed, the whole renderer group is SKIPped instead of misreported as spelling errors |
| `prerequisites` | Optional | Material-level prerequisites, see below |
| `builder_prerequisites` | Optional | **Builder-only** per-channel prerequisite switches (e.g. V-Ray's `translucencyMode` = 6 for the new SSS), shaped `{common_attr: {attribute, value}}`; the Convert path is unaffected |
| `output` | Optional | Material output attribute name, defaults to `outColor`. Used to enumerate shading engines and commit the wiring; `outColor` is a generic Maya attribute, so declaring it is rarely needed |
| `invert` | Optional | Material-level source-attribute inversion declaration, see below |

### Attribute Mapping Sections

Every top-level object other than `material` is an attribute mapping section (`base` / `specular` / `transmission` / `geometry` / `subsurface` / `coat` / `fuzz` / `emission`):

```json
"base": {
  "baseColor": "color",
  "baseColorWeight": "diffuseColorAmount",
  "metallic": "metalness",
  "roughness": "roughnessAmount"
}
```

- **Key** = universal attribute name (see table above)
- **Value** = the real Maya attribute name on this material node
- **Empty string `""` as value** means the renderer does not support this attribute — the transfer loop skips it automatically (e.g. VRayMtl has no `emissionWeight`)

You may also **omit an entire section**, which is equivalent to writing `""` for every attribute in it.

### Prerequisites

Some renderers require toggles or default values before attribute mapping makes sense. Two levels are supported:

**1. Material-level** — inside the `material` block, applied every time a material converts to this type:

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

**2. Attribute-level** — inside an attribute mapping section, keyed by universal attribute name; executed only when that universal attribute is actually processed in the main loop:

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

> Example meaning: on RedshiftMaterial metallic only takes effect with `refl_fresnel_mode=2` (metal mode), so it is attached to the `metallic` attribute.

Format rules:

| Rule | Description |
|---|---|
| Format | `{ "descriptive_key": { "attribute": "...", "value": ... } }` |
| `value` as array | Set via multi-argument setAttr (broadcast to three channels, float3) |
| Empty `attribute` or null `value` | Logged at DEBUG and skipped |
| Failure | Convert path (material / attribute level): **critical**, the whole material fails and the conversion aborts; Builder path (`builder_prerequisites`): recorded in `issues`, the build continues |

### The `invert` Block

Some source renderers store roughness as glossiness (the two are `1 - x` of each other), and whether they do may depend on a material toggle. `invert` flips the source value of the listed common attributes **before transfer**, so the target material receives the correct roughness:

```json
"material": {
  "invert": {
    "specularRoughness": { "attribute": "useRoughness", "value": 0 },
    "coatRoughness":     { "attribute": "useRoughness", "value": 0 },
    "fuzzRoughness":     { "attribute": "useRoughness", "value": 0 }
  }
}
```

| Rule | Description |
|---|---|
| Key | Common attribute name (ignored if the material has no non-empty mapping for it) |
| Value | `true` inverts unconditionally; `{ "attribute": "...", "value": ... }` inverts only when the source material's attribute equals `value` |
| Scalar | Written as `1 - x` |
| Texture / CC connection | A Maya `reverse` node is inserted on the edge into the target plug; **the source network is left untouched** |
| Node name | `{target_material}_{source_attribute}_invert` (e.g. `wood_aiStd_reflectionGlossiness_invert`), taken from the source glossiness attribute so it is not misread as "invert roughness" |
| Toggle read failure | Logged as WARN and treated conservatively as glossiness (inverted) |

> Example: VRayMtl's `reflectionGlossiness` stores glossiness when `useRoughness=0`, so `specularRoughness` is declared to invert under that condition; `roughnessAmount` (`roughness`) is a genuine roughness and is not declared.

### The `displacement` Block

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

| Field | Default | Description |
|---|---|---|
| `node_type` | `""` | Displacement node type. **Sentinel semantics**: `"displacementShader"` means "connect the texture directly to the SG's `displacementShader`", no new node created; any other type name triggers real node creation; empty means displacement unsupported |
| `displacementScale` | `""` | Strength attribute on the displacement node |
| `displacementTexture` | `""` | Input attribute receiving the texture on the displacement node |
| `file_source` | `outAlpha` | File node output used when connecting directly to the displacement node (grayscale maps usually take alpha) |
| `lyr_src` | `outAlpha` | Connection attribute from layeredTexture output to the displacement node in Builder full-chain mode. If the displacement input accepts color (e.g. Redshift `texMap`), set `outColor` |
| `output` | `displacement` | Output attribute from the displacement node to the shading engine (SG) |

Existing references: Arnold / V-Ray use the native `displacementShader` (sentinel path); Redshift uses a real `RedshiftDisplacement` node.

### Full Template

Copy and modify this template directly; placeholders are marked `<...>`:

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

### Real Example Excerpt

V-Ray's base/specular sections (note attribute name differences and handling of unsupported entries):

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

## Step 2: `bumpNormal.json` Renderer Section

Each renderer's `bump` / `normal` sections share one **unified field schema** (ordered by data-flow direction):

| Field | Description |
|---|---|
| `is_material_attribute` | `false` = standalone node mode (maya/arnold/redshift); `true` = material-embedded mode; no dedicated bump/normal node is created (V-Ray) |
| `node_type` | Node type for standalone mode; omitted in embedded mode |
| `input` | Input attribute receiving the upstream texture |
| `output` | Output attribute connecting downstream to the material; omitted in embedded mode |
| `scale` | Strength attribute |
| `is_normal` / `is_normal_value` | Optional, **must appear as a pair**; mode-switch attribute and its value(s) in normal mode. `is_normal_value` may be a scalar or an array (an array means every listed value is a normal mode; the first element is written when enabling the mode). Maya `bumpInterp`: 0=Bump, 1=Tangent Space Normals, 2=Object Space Normals (normal section uses `[1, 2]`); Redshift `inputType`, V-Ray `bumpMapType`: 0=bump / 1=Tangent Space Normal / 2=Object Space Normal (normal section also uses `[1, 2]`) |
| `normal_space` | Optional `{space: switch_value}` map (e.g. `{"tangent": 1, "object": 2}`). The converter writes the value matching the **source** normal space; a source object-space map on a target that cannot express it is reported in the result `issues` instead of being silently downgraded. Omitted = tangent-only target (e.g. Arnold `aiNormalMap` has no space switch). Declared values must belong to this section's `is_normal_value` |
| `file_source` | Texture node output attribute (default `outColor`) |
| `default_scale` | Default strength applied by the Builder |
| `path` | Only used by `normal.extra_nodes`: the node's **embedded** texture-path attribute (e.g. legacy `RedshiftNormalMap.tex0`). Non-empty means the node carries its own path and has no upstream connection |

### The Three Modes

| Mode | Representative Renderer | Detection |
|---|---|---|
| Standalone nodes, different types | Arnold (`aiBump2d` / `aiNormalMap`) | Node type directly determines bump vs normal |
| Shared type | Maya (`bump2d`), Redshift (`RedshiftBumpMap`) | Same node type for both; distinguished by the `is_normal` switch value |
| Embedded in material | V-Ray (`bumpMap` + `bumpMult` + `bumpMapType`) | `is_material_attribute: true`; no separate node — read/write material attributes directly |

### Authoring Example

Redshift section (shared type — bump and normal are the same node type, differing only in `is_normal_value`):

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

### Notes

- The top-level `common` section only backfills missing fields as defaults; write out every field explicitly in new renderer sections instead of relying on fallbacks
- **Never add custom fields without consumers** — fields must be consumed by conversion/build code (the validator checks attribute spelling, not whether fields are used)
- Without a renderer section, bump/normal conversion involving that renderer is skipped entirely (source state preserved)
- The `maya` section matters too: native Maya bump nodes connected to materials in cross-renderer scenes rely on it for detection
- `normal.extra_nodes` declares **extra node types that share the normal mode** (e.g. legacy `RedshiftNormalMap`): such a node stores its texture path inline in its `path` attribute, so conversion builds a `file` node (reusing an existing `place2dTexture`, otherwise creating `p2d_{node}`, with the file named `tex_{node}`) and then feeds the generic pipeline; `file_source` is inherited from the normal section, and `repeats`/`wrap`/`uvSet`/`flipY`/`unbiasedNormalMap` are not transferred and no color space is set; an empty `path` is treated as a skip

---

<a id="cc-node-config"></a>

## Step 3: Color correction nodes

### Add or Extend CC Node Configuration

1. **Inspect a real node in Maya.** Load the plugin and record its name, the exact case-sensitive node type, input and output plugs, mode switches, attribute names, types, defaults and hard limits. UI labels may differ from plug names.
2. **Create one file per node type.** Save `<node_type>.json` in [colorCorrection](../config/colorCorrection/). Match `renderer` to the material JSON. Materials sharing a CC type use the same file.
3. **Choose the direction.** Sources are identified by node type. Conversion targets and Builder use the single `default_target: true` node per renderer. Set this to `false` for an additional source type. Keep modes of the same node in one file with mutually exclusive `when` conditions. List only writable modes in `target_modes`, in preference order.

**Scope.** Under the currently supported renderers, adding or extending a CC node requires only adding or editing `<node_type>.json` in [colorCorrection](../config/colorCorrection/) with no Python changes. Adding a brand-new renderer still requires updating validation code such as the renderer whitelist in `schema.py` (see the scope note above). A new CC node configuration and full renderer support are different steps.

This fictional `ExampleColorCorrect.json` assumes a scalar multiplier named `level` with neutral value 1. A value of 2 decodes to RGB `gain` (2, 2, 2). Replace the example names with real ones. See [Arnold](../config/colorCorrection/aiColorCorrect.json) and [V-Ray with multiple modes](../config/colorCorrection/VRayColorCorrection.json).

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

Each mapping's `encoding` determines the native Maya attribute type and the common parameter type (see the table below). Do not write `type` on parameter or `derived` mappings (it is rejected as an unknown field). `common.json` parameter entries keep `type`, `neutral` and `combine`; the common Hue period is fixed at 360 degrees and is not declared in `common.json`. Field sets are fixed: any field not listed below is an ERROR, and the filename must equal `<node_type>.json`.

**Top-level fields (`<node_type>.json`)**

| Field | Required | Description |
|---|---|---|
| `node_type` | Yes | Non-empty Maya node type name (case-sensitive), must equal filename `<node_type>.json`; must be unique across the directory. |
| `renderer` | Yes | Non-empty string matching the material JSON's `renderer`; full Config Validation checks that a material config exists for it (except `maya`). Material `renderer` values are currently limited by the `schema.py` whitelist; see the scope note above. |
| `plugin` | Yes | Non-empty plugin module name; Config Validation checks plugin load state and skips the whole group if loading fails. |
| `default_target` | Yes | Boolean; exactly one `true` per `renderer`, used as conversion target and Builder default; other source-only nodes set `false`. A `true` node requires at least one `target_modes` entry. |
| `input` / `output` | Yes | Non-empty CC input plug name / output plug name. |
| `target_modes` | Yes | Array of target mode ids in preference order; unique, must reference declared non-unsupported modes; non-empty when `default_target: true`. |
| `modes` | Yes | Array of modes with unique `id` within the file; see below. |

**`common.json` (required) common parameter definitions (top-level `parameters` object is required and the only allowed top-level field)**

| Field | Required | Description |
|---|---|---|
| `parameters.<name>` | Yes | Non-empty common parameter name; node mappings must reference parameters declared here. |
| `type` | Yes | `rgb` or `float`. |
| `neutral` | Yes | `rgb`: three finite numbers; `float`: a finite number; only `contrast_pivot` allows `null` (no universal neutral value). |
| `combine` | Yes | `rgb`: `multiply` or `add`; `float`: `single`. |

The current built-in parameters are the seven common parameters in [common.json](../config/colorCorrection/common.json) (`gain`, `offset`, `gamma`, `contrast`, `contrast_pivot`, `saturation`, `hue`). Adding a common parameter requires confirming codec, mapping, validation and test support; new math is not obtained automatically from JSON alone. The common Hue period is fixed at 360 degrees.

**`modes[]` and `when`**

| Field | Required | Description |
|---|---|---|
| `id` | Yes | Non-empty mode id, unique within the file. |
| `when` | Yes | Condition array; each item is an object with required `attribute` (non-empty switch attribute name) and required `value` (boolean or finite number). The same attribute cannot repeat or conflict within one mode; different modes' `when` conditions must be mutually exclusive (cannot match the same switch values). |
| `unsupported_reason` | No | Non-empty string; marks the mode unsupported, cannot be listed in `target_modes`; a matching source reports `unsupported_mode` WARN and is treated as an unknown source mode. |
| `params` | Yes | Parameter mapping array, see below. |

**`params[]` mapping fields**

| Field | Required | Description / default / applicability |
|---|---|---|
| `parameter` | Yes | Common parameter name; must be declared in `common.json`. |
| `attribute` | Yes | Native CC attribute name (non-empty). |
| `encoding` | Yes | Encoding type; determines native and common types, which must match. See below. |
| `algorithm` | Conditional | Required for `contrast` / `saturation` / `hue` and forbidden for other parameters: `contrast` allows `linear`, `power`; `saturation` allows `hsv_scale`, `midpoint_scale`, `unknown`; `hue` allows `hsv_rotation`, `unknown`. `unknown` and `power` mappings are not writable (`power` is an approximate rule) and are detection/report-only; source and target algorithm families must match before writing. |
| `fixed_pivot` | No | Only for `contrast` with `algorithm: linear`, a finite number; a linear contrast mode must declare exactly one of `fixed_pivot` or a `contrast_pivot` mapping in the same mode. |
| `range` | No | `[min, max]` two-element array; endpoints are `null` or finite numbers and min ≤ max. Declares the encodable hard range of the native attribute, checked on encoding and target readback; Config Validation also checks it does not exceed the actual Maya attribute hard bounds. |
| `period` | Conditional | Required only for `hue_degrees`: finite number > 0, raw units per 360-degree turn; forbidden for other encodings. |
| `center` | Conditional | Required only for `hue_degrees`: finite neutral raw value; forbidden for other encodings. |
| `writable` | No | Boolean, default `true`; `false` means detection/report-only: non-neutral source values report WARN and do not enter common parameters, and the target never writes that mapping. |
| `accepts` | No | Support-range/combination guard object requiring at least one of `range`, `values`, `requires`; see below. |
| `derived` | No | Non-empty array of derived outputs; each item allows only `parameter`/`attribute`/`encoding`/`range`/`value`, no `type`; see below. Mappings with `derived` are skipped on the source side and used only for target encoding. |
| `target_only` | No | Boolean, default `false`; when `true`, skipped completely on the source side (not read or inferred) and used only for target encoding (e.g. V-Ray Advanced Contrast is not misread as source Gamma). |

`accepts`:

| Field | Description |
|---|---|
| `range` | Same two-element format and numeric checks as `range`; out-of-range values report `out_of_scope`. |
| `values` | Non-empty array of finite numbers; values outside the allowed list (float32 tolerance) report `out_of_scope`. |
| `requires` | `{parameter: [allowed_value, ...]}` object; parameter names must be declared in `common.json`, allowed values are non-empty arrays of finite numbers; unmet combinations report `unsupported_combination`. |

When `accepts` fails on the source side, the parameter reports WARN and is removed from common parameters; when target planning fails it reports WARN and does not write that parameter. Other representable parameters and usable wiring continue. The current implementation applies `accepts` checks to regular parameter mappings; the dedicated `contrast` / `contrast_pivot` evaluation branch does not apply `accepts`, so use `range` to constrain its native range.

`derived[]` (non-empty array of objects; `encoding` is required and is `constant` or `power`). `attribute` is required for both encodings: a non-empty string naming the native attribute on the target CC node, and it must be unique within the same `derived` array; `range` is optional and, when declared, is range-checked (and checked against Maya hard bounds).

| `encoding` | Required fields | Behavior |
|---|---|---|
| `constant` | `value` (finite number); `parameter` forbidden | Writes the constant. |
| `power` | `parameter` (common parameter name declared in `common.json`); `value` forbidden | Computes `common value of parameter ** common value of the owning mapping` (e.g. the Gamma combination's `adv_brightness = gain ** gamma`). |

`encoding` choices:

| `encoding` | Native Maya type | Common type | Decode / encode |
|---|---|---|---|
| `identity_rgb` | `float3` / `double3` | `rgb` | Direct component mapping. |
| `broadcast_float` | `float` / `double` | `rgb` | Scalar broadcasts to `(v, v, v)`; encoding requires equal RGB components. |
| `pow2_stops` | `float` / `double` | `rgb` | Exposure stops: `gain = 2 ** stops`; `stops = log2(gain)`; requires uniform RGB and gain > 0. |
| `identity_float` | `float` / `double` | `float` | Direct scalar mapping. |
| `plus_one_float` | `float` / `double` | `float` | `common = raw + 1`; `raw = common - 1` (e.g. V-Ray saturation). |
| `scale2_float` | `float` / `double` | `float` | `common = raw × 2`; `raw = common / 2` (e.g. Redshift contrast). |
| `hue_degrees` | `float` / `double` | `float` | Only for `parameter: "hue"`: `degrees = (raw - center) × 360 / period`; encoding converts with `period`/`center` and selects the nearest-to-`center` period representative inside `range`; `period`/`center` are required. |

**Select the mapping.** Reuse the seven parameters in [common.json](../config/colorCorrection/common.json). Use gray and color samples to distinguish multiplication, addition and exposure stops before choosing `gain` or `offset`. Existing algorithms only require a new JSON file. For a known but unverified parameter, use `writable: false` to report non-neutral values in `issues`. Undeclared attributes are not detected. For new math, extend the generic codec, validation and tests before enabling writes. Keep renderer-specific branches out of Python.

**Standalone check (CC directory only).** Run this command at the repository root. No errors and exit code 0 indicate `config/colorCorrection/` is structurally valid. It calls `validate_color_correction_files`, which checks the CC directory, `common.json`, node fields, encoding/common-type matching, algorithms, ranges, `accepts`, `derived`, `target_modes` and one unique `default_target` per renderer; it does not check the material `renderer` whitelist, CC/material renderer cross-references, `bumpNormal.json` or live Maya attributes/hard ranges. One invalid file prevents the whole CC directory from loading (`ConfigLoader` logs ERROR and clears CC configs; see [conversion spec](CONVERSION_SPEC.md#cc-missing-config)).

```shell
python -B -c "from material_convert.core.config.schema import validate_color_correction_files as check; errors = check(); print(*errors, sep='\n'); raise SystemExit(bool(errors))"
```

**Full validation.** Restart the tool and run **Log → Config Validation** in Maya. It first runs full offline validation (material configs + `bumpNormal.json` + CC configs + cross-config references, including a material config for the CC `renderer`), then creates temporary nodes to check plugins, `node_type`, attribute spelling/types/enums/hard ranges. A plugin SKIP needs a retest with the plugin installed. Exercise the new source and the renderer’s default target separately. Check mode and parameter readback, SG wiring and the Builder full chain. Compare bypass, neutral and non-neutral linear EXRs with identical ACEScg inputs against [section 3 of the conversion spec](CONVERSION_SPEC.md#cc). Record experimental results in the spec.

## Verification Workflow

### 1. Manually Verify node_type

Maya node type names are case-sensitive; always verify before authoring:

```python
import maya.cmds as cmds
n = cmds.shadingNode("YourMaterialType", asShader=True)   # A warning "Unrecognized node type" means the name is wrong
cmds.delete(n)                             # Delete immediately after verification
```

### 2. Debug Config Validation (Recommended)

Run **Config Validation** from the Log tab: the validator creates temporary nodes in Maya and checks every JSON's `node_type` and all mapped attributes (including prerequisites, invert and displacement) against real spelling, then cleans up the temporary nodes.

- Plugin not installed / fails to load → the entire renderer group is SKIPped, **never misreported as spelling errors**
- Results go into the unified log stream, filterable by level/source

### 3. Functional Regression

Pure Python tests run without Maya:

```
python -m pytest tests/ -v
```

Maya integration tests (local, real nodes/plugins, covering the cross-conversion matrix):

```
mayapy -m unittest discover -s tests/mayapy -t tests -v
```

Finally you may reload the tool in Maya and do a round-trip conversion test (materials with bump, CC, and displacement chains are the most representative).

---

## Boundaries & Notes

### Builder Auto-registration and Limitations

- New material JSON files **appear automatically in the Material Builder / Batch Builder dropdowns** — no registration needed
- However, the Builder only supports implemented channel strategies: `color` / `float` / `roughness` / `normal_bump` / `displacement`. New plain attributes still require extending Python chain-building functions; JSON alone is not enough
- Weight attributes for color channels derive from `color_weight_pairs` in `common.json` — no extra configuration needed
- The `Use Full Builder Pipeline` toggle on both Builder panels applies to **`specularRoughness` only** (colorCorrect + layeredTexture + ramp); `metallic` / `opacity` are always direct. The full-chain ramp stops come from `ramp_stops` in `config/builder_naming.json` (default black→white)
- Builder-only per-channel switches go in `material.builder_prerequisites` (e.g. V-Ray `translucencyMode` = 6 for the new SSS) — never hardcode them in Python

### colorSpace Auto-expansion

Attribute keywords used by the Colorspace tab's automatic matching (Channel Driver) expand **dynamically** from all material JSON mappings; new renderers need no manual edits to `config/colorSpace.json`.

### Naming Suffix Conventions

Internally, code uses a fixed abbreviation map for naming new nodes:

```
arnold → ai    redshift → rs    vray → vray
```

E.g. bump nodes `{source}_{short}{Bump|Nrm}`, CC nodes `{sourceCC}_{short}`, displacement nodes `{sourceMaterial}_{short}Disp`. Driven by the `renderer` key; no configuration needed.

### Other Rules

- All nodes are created via `cmds.shadingNode(asShader=True/asUtility=True)` to guarantee Hypershade registration — this is code behavior, irrelevant while authoring JSON, but useful when debugging "new nodes invisible in Hypershade"
- Old nodes are never deleted after conversion, only disconnected from the shading engine

---

## Checklist

Complete list for adding a material type (currently for the supported renderers; a brand-new renderer first requires handling the `schema.py` whitelist and related validation limits):

- [ ] Verified the real Maya node type name via `cmds.shadingNode` (case-sensitive)
- [ ] `config/material/<NodeType>.json`: `material` block contains `node_type` / `renderer` (current whitelist: arnold/redshift/vray) / `uiPanel_display_name`
- [ ] Attribute section keys match the universal attribute table exactly; unsupported entries use `""` or omit the section
- [ ] Attributes needing toggles/defaults have prerequisites configured (material-level or attribute-level)
- [ ] Source attributes stored as glossiness (inverse of roughness) are declared in `material.invert` (with the toggle condition)
- [ ] `displacement` block filled correctly per sentinel semantics (or confirmed unsupported)
- [ ] `bumpNormal.json` has a same-named `renderer` section (bump + normal), with the correct mode among the three
- [ ] CC filenames match node types and each renderer has one default target; adding a CC node configuration itself needs no Python changes (except for a brand-new renderer).
- [ ] Test source and target modes separately, confirm unsupported non-neutral values appear in `issues`, and record the maximum linear EXR channel error (≤ 0.05).
- [ ] Ran Log-tab Config Validation: no ERROR/WARN (whole-group SKIP due to missing plugins is normal)
- [ ] `python -m pytest tests/ -v` passes
- [ ] `mayapy -m unittest discover -s tests/mayapy -t tests -v` passes locally (a new material type is picked up by the cross-conversion matrix automatically)
- [ ] Round-trip conversion tested inside Maya (covering bump/CC/displacement chains)

---

## Troubleshooting

| Symptom | Root Cause |
|---|---|
| Conversion does nothing | `material.node_type` mismatches the real Maya type name (case-sensitive) |
| New material missing from dropdowns | JSON parse failure (check ConfigLoader ERROR logs); or file not under `config/material/` |
| Some attributes arrive empty | Value is `""` (treated as unsupported); or key mismatches the universal attribute table |
| Bump/normal not converted | Missing renderer section in `bumpNormal.json`, or its key differs from the material JSON's `renderer` value |
| CC chain not converted or target plug unwired | The whole `colorCorrection/` directory is missing or invalid (whole directory not published; upstream plugs pass through as ordinary connections); the source CC is unrecognized (type not in loaded config); or the source CC is recognized but the target renderer has no CC config (connected raw input is direct-connected; constant-only input is critical; an indirect chain reports `unsupported` and stays unwired; see [conversion spec](CONVERSION_SPEC.md#cc-missing-config)) |
| Validation reports attribute not existing | Mapped Maya attribute name misspelled; whole-group SKIP means the plugin isn't installed (normally ignored) |
| Hue conversion results off | `period` / `center` / `range` mismatch the renderer's actual scale or hard bounds |
| No displacement node created | `node_type` is the sentinel `displacementShader` (expected direct-to-SG); or `displacementTexture` empty (treated as unsupported) |
