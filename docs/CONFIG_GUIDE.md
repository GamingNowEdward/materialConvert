# Renderer JSON Authoring Guide

**English** | [简体中文](CONFIG_GUIDE_zh.md)

## Overview

The tool's **attribute mapping is config-driven**: all renderer attribute mappings are defined in JSON files under `config/`, with zero hardcoded attribute names in Python code (conversion behavior itself is implemented in code). Adding support for a new renderer material = **adding JSON files, no business code changes required**.

**Data flow:**

```
Source material attributes → [Source JSON config] → Universal format → [Target JSON config] → Target material attributes
```

### The Three Files Involved

| File | Required | Purpose | Behavior When Missing |
|---|---|---|---|
| `config/material/<NodeType>.json` | **Required** | Material node metadata + attribute mapping + displacement config | The tool does not recognize the material at all |
| `config/bumpNormal.json` | Strongly recommended | Bump/normal node mappings (source by node type, target by `renderer`) | Bump/normal conversion is skipped |
| `config/colorCorrection/` | Strongly recommended | Color correction (CC) node mapping (source by node type, target by `renderer`) | CC chain not converted; texture connects directly to target attributes |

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
| `renderer` | ✅ | Renderer lookup key. Built-in values are `"arnold"`, `"redshift"`, and `"vray"`; custom renderer keys are allowed. Looks up sections in `bumpNormal.json` / `colorCorrection/` and drives per-renderer logic such as Alpha Is Luminance |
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

<a id="cc-setup"></a>

## Step 3: Color correction nodes

### Add a CC node for a new renderer

1. **Inspect a real node in Maya.** Load the plugin and record its name, the exact case-sensitive node type, input and output plugs, mode switches, attribute names, types, defaults and hard limits. UI labels may differ from plug names.
2. **Create one file per node type.** Save `<node_type>.json` in [colorCorrection](../config/colorCorrection/). Match `renderer` to the material JSON. Materials sharing a CC type use the same file.
3. **Choose the direction.** Sources are identified by node type. Conversion targets and Builder use the single `default_target: true` node per renderer. Set this to `false` for an additional source type. Keep modes of the same node in one file with mutually exclusive `when` conditions. List only writable modes in `target_modes`, in preference order.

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

Each `encoding` determines the native Maya attribute type and the common parameter type (for example `broadcast_float` reads a scalar native attribute as RGB `gain`). Do not write `type` on parameter or `derived` mappings; the loader derives the native type for Config Validation, and removing that field is required. `common.json` parameter entries keep `type`, `neutral` and `combine`; the common Hue period is fixed at 360 degrees and is not declared there. Each node's Hue mapping still declares its own `period` and `center`.

**Select the mapping.** Reuse the seven parameters in [common.json](../config/colorCorrection/common.json). Use gray and color samples to distinguish multiplication, addition and exposure stops before choosing `gain` or `offset`. Existing algorithms only require a new JSON file. For a known but unverified parameter, use `writable: false` to report non-neutral values in `issues`. Undeclared attributes are not detected. For new math, extend the generic codec, validation and tests before enabling writes. Keep renderer-specific branches out of Python.

**Validate the new node.** Run this command at the repository root. No errors and exit code 0 indicate a valid CC directory. One invalid file prevents the whole CC directory from loading.

```shell
python -B -c "from material_convert.core.config.schema import validate_color_correction_files as check; errors = check(); print(*errors, sep='\n'); raise SystemExit(bool(errors))"
```

Restart the tool and run **Log → Config Validation** in Maya. A plugin SKIP needs a retest with the plugin installed. Exercise the new source and the renderer’s default target separately. Check mode and parameter readback, SG wiring and the Builder full chain. Compare bypass, neutral and non-neutral linear EXRs with identical ACEScg inputs against [section 3 of the conversion spec](CONVERSION_SPEC.md#cc). Record experimental results in the spec.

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

Complete list for adding a new renderer material type:

- [ ] Verified the real Maya node type name via `cmds.shadingNode` (case-sensitive)
- [ ] `config/material/<NodeType>.json`: `material` block contains `node_type` / `renderer` (built-in: arnold/redshift/vray) / `uiPanel_display_name`
- [ ] Attribute section keys match the universal attribute table exactly; unsupported entries use `""` or omit the section
- [ ] Attributes needing toggles/defaults have prerequisites configured (material-level or attribute-level)
- [ ] Source attributes stored as glossiness (inverse of roughness) are declared in `material.invert` (with the toggle condition)
- [ ] `displacement` block filled correctly per sentinel semantics (or confirmed unsupported)
- [ ] `bumpNormal.json` has a same-named `renderer` section (bump + normal), with the correct mode among the three
- [ ] CC filenames match node types and each renderer has one default target.
- [ ] Test source and target modes separately, confirm unsupported non-neutral values appear in `issues`, and record the maximum linear EXR channel error (≤ 0.05).
- [ ] Ran Log-tab Config Validation: no ERROR/WARN (whole-group SKIP due to missing plugins is normal)
- [ ] `python -m pytest tests/ -v` passes
- [ ] `mayapy -m unittest discover -s tests/mayapy -t tests -v` passes locally (a new renderer is picked up by the cross-conversion matrix automatically)
- [ ] Round-trip conversion tested inside Maya (covering bump/CC/displacement chains)

---

## Troubleshooting

| Symptom | Root Cause |
|---|---|
| Conversion does nothing | `material.node_type` mismatches the real Maya type name (case-sensitive) |
| New material missing from dropdowns | JSON parse failure (check ConfigLoader ERROR logs); or file not under `config/material/` |
| Some attributes arrive empty | Value is `""` (treated as unsupported); or key mismatches the universal attribute table |
| Bump/normal not converted | Missing renderer section in `bumpNormal.json`, or its key differs from the material JSON's `renderer` value |
| CC chain not converted, texture direct-connected | Target renderer unconfigured in `colorCorrection/` (expected degradation), or `node_type` empty |
| Validation reports attribute not existing | Mapped Maya attribute name misspelled; whole-group SKIP means the plugin isn't installed (normally ignored) |
| Hue conversion results off | `period` / `center` / `range` mismatch the renderer's actual scale or hard bounds |
| No displacement node created | `node_type` is the sentinel `displacementShader` (expected direct-to-SG); or `displacementTexture` empty (treated as unsupported) |
