# Configuration Reference

**English** | [简体中文](CONFIGURATION_zh.md)

**Documentation home:** [README](../../README.md) | [简体中文 README](../README_zh.md)

**Related documents:** [Conversion specification](CONVERSION.md) · [简体中文](CONVERSION_zh.md) | [Color correction specification](COLOR_CORRECTION.md) · [简体中文](COLOR_CORRECTION_zh.md) | [Compatibility and known limitations](../guide/COMPATIBILITY.md) · [简体中文](../guide/COMPATIBILITY_zh.md)

This guide documents every configuration field according to the current JSON files under `config/`, the offline `schema`, `ConfigLoader`, and the consumer code. All renderers share the same configuration structure and conversion paths, so this guide has no per-renderer chapters; examples use synthetic `example` / `Example*` names, and the shipped JSON files follow the same schema.

<a id="configuration-system"></a>
## 1. Configuration System

### Data Flow

<a id="data-flow"></a>

```text
source material attributes → [source material JSON: attributes, bump/normal, displacement, CC] → common format
                          → [target material JSON: attributes, bump/normal, displacement, CC] → target material attributes
```

- **Attributes and the joint metallic model** use the common attribute names in `config/material/common.json` as the intermediate contract: source configuration translates Maya native attributes into common names, and target configuration translates common names back into native attributes.
- **Bump/normal, displacement, and color correction (CC)** are driven by `config/bumpNormal.json`, the `displacement` block in material JSON, and `config/colorCorrection/`. The converters identify the source configuration by source node type and look up the target configuration by `renderer` identifier.
- **Material Builder / Batch Builder** build networks from the same material JSON, `bumpNormal.json`, CC default target, `builder_naming.json`, and `texture_channels.json`.
- **Colorspace auto-matching** uses `texture_channels.json`, `colorSpace.json`, and all material JSON attribute mappings to compute a role and then resolve it to a Maya color space name that is actually available.
- Python business code does not hard-code renderer names, node types, or renderer-specific attribute branches; these identifiers and policies are declared in JSON. Generic algorithms, Builder channel strategies, the Maya `file` + `place2dTexture` texture chain, and CC encode/decode remain implemented in code.

### Configuration Files

<a id="config-files"></a>

| File | Purpose | Load behavior when missing or invalid |
|---|---|---|
| `config/renderers.json` | Renderer registry: valid identifiers, naming abbreviations, Alpha Is Luminance policy, native groups, shading-engine slots, foreign-node compatibility hints | Logs ERROR and atomically rejects the whole registry; material, `bumpNormal.json`, and CC configuration that depend on the registry are not published, no built-in allow-list fallback is used, and there is no cascade of unknown-renderer errors; `material/common.json`, `builder_naming.json`, `colorSpace.json`, and `texture_channels.json` still load |
| `config/material/common.json` | Common attribute names and color-weight pairs | A loader read failure logs ERROR and raises; offline validation reports a missing file or invalid JSON |
| `config/material/<NodeType>.json` | Metadata, attribute mappings, prerequisites, inversion, weight folding, limitations, displacement, and joint metallic model for one material type | An invalid file (unregistered/native renderer, invalid conversion rules, etc.) logs ERROR and skips that material; duplicate `node_type` keeps the first in sorted file order and logs ERROR for the rest |
| `config/bumpNormal.json` | Per-renderer bump/normal node mappings plus `common` defaults | A missing renderer section skips bump/normal handling; an unknown renderer or a non-native section without a matching material logs ERROR and skips the section; a missing file or invalid JSON makes loading fail |
| `config/colorCorrection/common.json` and `<node_type>.json` | CC common parameters and each CC node's modes, encodings, algorithms, ranges, and derived outputs | Any validation error logs ERROR and rejects the whole CC directory (no partial index is published); no CC node is recognized |
| `config/builder_naming.json` | Builder node name prefixes/suffixes, quick-select-set prefix, layeredTexture and ramp initial values | Missing file leaves an empty naming table in the loader (Builder cannot create nodes correctly); offline validation reports the missing file |
| `config/texture_channels.json` | Texture file extensions, ignore words, channel aliases and channel attributes | Missing file returns an empty channel table from the loader; scanner load failure logs ERROR and raises; offline validation reports the missing file |
| `config/colorSpace.json` | Mapping from colorspace roles to Maya colorspace-name aliases and attribute-role keywords used by the channel driver | Missing file leaves an empty configuration so no role resolves (result is `INVALID`); the offline schema currently does not validate this file |

See [Validation](#validation) for the complete validation coverage.

### Load Order and Publication Rules

<a id="loading-rules"></a>

`ConfigLoader` loads and publishes configuration in this order:

1. **Renderer registry**: atomic validation; on failure it logs errors and does not publish material, bump/normal, or CC configuration.
2. **Material common attribute table**: reads `color_weight_pairs` and each group's key names from `material/common.json`.
3. **Material configuration** (only when the registry is valid): reads files in sorted filename order; files with an unknown or native `renderer` or invalid conversion rules are skipped with ERROR; duplicate `node_type` keeps the first sorted entry.
4. **Bump/normal configuration** (only when the registry is valid): the `common` section is merged as defaults into each renderer section; sections with an unknown renderer, or non-native sections without a material configuration, log ERROR and are skipped.
5. **Color correction configuration** (only when the registry is valid): validates the whole directory for structure and semantics first, then builds two indexes: `cc_by_node_type` (source node recognition, including non-default target nodes) and `cc_target_by_renderer` (one unique `default_target` per renderer). Any error rejects the entire directory.
6. **Builder naming, colorspace, and texture channels**: loaded independently of the registry.

Loader fallbacks when registry information is unavailable: node naming abbreviation falls back to the renderer ID, `alpha_is_luminance` is treated as `true`, and shading-engine slots fall back to `surfaceShader` / `displacementShader`.

---

<a id="renderer-registry"></a>
## 2. Renderer Registry

`config/renderers.json` is the single source of truth for valid renderer identifiers and renderer-level policies (example: [`config/renderers.json`](../../config/renderers.json)).

### Structure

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

### Fields

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| root object | object | yes | — | Only the `renderers` field is allowed; other top-level fields are ERROR |
| `renderers` | object | yes | — | Non-empty object keyed by renderer identifier; an empty object is not allowed |
| `renderers.<id>` | object | yes | — | Renderer entry; may be an empty object `{}`. ID must be a non-empty string and cannot be the reserved name `common` |
| `short_name` | string | no | renderer ID | Renderer-level node naming abbreviation; when declared it must be a non-empty string |
| `alpha_is_luminance` | boolean | no | `true` | Whether Alpha Is Luminance auto-enabling runs on source textures upstream of the target material after a successful conversion |
| `native` | boolean | no | `false` | Whether this is a Maya native group; a native group has no standalone material configuration and cannot be used as `material.renderer` |
| `surface_slot` | string | no | `surfaceShader` | Shading-engine (SG) surface slot; must be a valid simple identifier (`str.isidentifier()`) |
| `displacement_slot` | string | no | `displacementShader` | SG displacement slot; must be a valid simple identifier |
| `native_patterns` | array of string | no | `[]` | Upstream node types that should produce a compatibility warning during cross-renderer conversion; entries must be unique, valid simple identifiers |

### Rules and Consumer Behavior

- **Strict types**: boolean fields accept only JSON `boolean`, never strings or numbers; unknown fields are ERROR; duplicate JSON keys (top level, renderer IDs, or inside entries) are ERROR even when values match, and reject the entire registry atomically. Duplicate-key checking is currently done only for `renderers.json`, not every JSON file.
- **Slot rules**: `surface_slot` and `displacement_slot` must differ, `surface_slot` cannot be `displacementShader`, and `displacement_slot` cannot be `surfaceShader`. Converters and Builder prefer the dedicated slot on an SG and fall back to the standard slot when the attribute does not exist (Builder logs WARN on fallback; the converter reports the fallback at DEBUG level).
- **Registered but unused**: renderers with no material or node configuration yet are allowed and do not report errors, supporting incremental addition.
- **Cross references**: material `material.renderer`, CC file `renderer`, and renderer sections in `bumpNormal.json` must use registered IDs. A `native: true` group may appear in CC and `bumpNormal.json` without requiring a material configuration; a non-native renderer's CC node and `bumpNormal.json` section require at least one material configuration with the same `renderer`. A renderer may have multiple materials and multiple CC nodes, but CC configuration must have exactly one `default_target: true` per renderer.
- **Naming abbreviation**: conversion node names use the renderer-level `short_name`: bump/normal `{source_node}_{short}{Bump|Nrm}`, CC `{source_cc}_{short}`, displacement `{source_material}_{short}Disp`. It falls back to the renderer ID when absent. It is distinct from the material JSON `material.short_name` (converted material name suffix); they do not substitute for each other. Builder node names come from `builder_naming.json`.
- **Alpha Is Luminance**: `alpha_is_luminance` controls whether, after conversion and all SG rewiring succeed for the target renderer, the converter scans target material connections, recursively traces upstream, and enables `alphaIsLuminance` on source texture nodes. The `opacity` channel is exempt; when `false`, the fix logs DEBUG and skips before scanning, without adding an `issues` entry. A cross-renderer export from a source material declaring `metallic_model` also skips this fix to avoid modifying shared source `file` nodes.
- **Foreign node hints**: during cross-renderer conversion, upstream history containing nodes matching another renderer's `native_patterns` logs a non-critical WARN issue (they may not evaluate in the target renderer) without rewiring the network; the same nodes upstream of displacement texture cause a WARN and skip transfer. Upstream inspection failures are also recorded as issues.
- **Plugins are not in the registry**: material plugin remains in `material.plugin`, and CC plugin remains in the CC file's `plugin`; one native group may contain nodes from different plugins.
- **Missing registry**: missing file, invalid JSON, structural errors, or duplicate keys reject the entire registry with ERROR; fix and reload the tool.

---

<a id="common-attributes"></a>
## 3. Common Attributes

`config/material/common.json` defines the common attribute name space for the intermediate conversion format and the color-weight pairs (example: [`config/material/common.json`](../../config/material/common.json)).

### Structure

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

- `color_weight_pairs`: optional array, default `[]`; each entry is a two-element `[color_common_attr, weight_common_attr]` array. Used for automatic black-color weight zeroing, Builder color-channel weight enabling, and `fold_weight` weight folding. It must be maintained when adding color attributes.
- Every other key is a group name whose value must be an object; its **keys** are the allowed common attribute names. The loader and conversion loop read only those keys; the string values inside group objects are not consumed. Group names and common attribute names are the reference basis for validation, `fold_weight`, and `limitations`.

### Built-in Common Attributes

| Group | Common attributes |
|---|---|
| `base` | `baseColor`, `baseColorWeight`, `metallic`, `roughness` |
| `specular` | `specularWeight`, `specularColor`, `specularRoughness`, `specularAnisotropy`, `ior` |
| `transmission` | `transmissionWeight`, `transmissionColor` |
| `geometry` | `normal_bump`, `opacity`, `thinWalled` |
| `subsurface` | `subsurfaceWeight`, `subsurfaceColor`, `subsurfaceRadius`, `subsurfaceScale` |
| `coat` | `coatWeight`, `coatColor`, `coatRoughness`, `coatIor` |
| `fuzz` | `fuzzWeight`, `fuzzColor`, `fuzzRoughness` |
| `emission` | `emissionWeight`, `emissionColor` |
| `displacement` | `displacementScale`, `displacementTexture` (handled by the dedicated displacement module) |

### Rules

- **The main attribute transfer loop** iterates every common attribute declared in `common.json` and applies `1 - x` inversion to channels declared by `material.invert`. `normal_bump`, `displacementScale`, and `displacementTexture` are always skipped by the main loop and handled by the bump/normal and displacement modules.
- **Color-weight pairs**: when the source color constant is exactly `(0, 0, 0)` and the paired weight is a constant positive number and neither is connected, collection treats the weight as `0` (without modifying the source scene). When Builder builds a color channel, it sets the target material's corresponding weight attribute to `1` if it is mapped and exists.
- **Weight folding**: if source and target materials disagree on `fold_weight` for a color-weight pair, conversion folds or unfolds the weight; see [Material Configuration](#material-config).
- **Mapping consistency**: keys in material JSON attribute sections must use the declared common attribute names with exact case. Offline cross validation reports **WARN** (not ERROR) for a non-empty mapped key that is not declared in `common.json`, but the conversion loop only iterates declared common attributes, so extra keys are not transferred. An empty string `""` means the attribute is unsupported.
- **Extension boundary**: adding a common attribute requires updating `common.json`, material mappings, `color_weight_pairs` (if it is a color-weight pair), colorspace roles, and tests. Builder implements only fixed channel strategies; adding a new ordinary Builder attribute still requires Python code.

---

<a id="material-config"></a>
## 4. Material Configuration

### File Location and Naming

<a id="material-file"></a>

- Files live in `config/material/`; matching the Maya node type as the filename is recommended but not required. The program uses `material.node_type` as the primary key.
- The reserved filename `common.json` is skipped by the loader and is not a material.
- Duplicate `node_type` in the directory reports ERROR in offline validation; the loader loads in sorted filename order, keeps the first, and logs ERROR for the rest.
- Material types automatically appear in the Material Builder / Batch Builder dropdown without extra registration.

### `material` Metadata Block

<a id="material-metadata"></a>

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `node_type` | string | yes | — | Non-empty Maya node type name, exact case match to the actual type; primary key for material identification, target selection, and UI |
| `renderer` | string | yes | — | Non-empty string; must be registered in `renderers.json` and cannot be a `native: true` group |
| `uiPanel_display_name` | string | yes | — | Non-empty UI dropdown display name |
| `plugin` | string | no | `""` | Renderer plugin module name; Builder attempts to load it before building, and Config Validation uses it to mark the whole group SKIP when unavailable |
| `short_name` | string | no | `""` | Material-level converted-name suffix; target material node name is `{source_material}_{short_name}`; uses `"converted"` when empty |
| `output` | string | no | `"outColor"` | Material output attribute name; used to enumerate SGs and commit wiring, and Builder connects it to the SG surface slot; empty string falls back to `"outColor"` |
| `prerequisites` | object | no | `{}` | Material-level prerequisites, `{label: {"attribute": "...", "value": ...}}`; applied on every conversion to this material or Builder build |
| `builder_prerequisites` | object | no | `{}` | **Builder-only** per-channel prerequisite switches, `{common_attr: {"attribute": "...", "value": ...}}` |
| `invert` | object | no | `{}` | Source attribute inversion declarations, see below |
| `fold_weight` | array of string | no | `[]` | Declares which color attributes this material stores already multiplied by their weight (no separate weight attribute), see below |
| `emission_scale` | positive number or object | no | `1` | Native emission divisor `D` declaration; fixed positive number, scene numeric attribute, or boolean switch selecting two divisors; omitted means fixed `1`, see below |
| `emission_weight_connection_warning` | nonempty string | no | none | Records a WARN and an issue after connecting the target `emissionWeight`. Only `RedshiftMaterial` declares this warning: Redshift may ignore the shader input at render time. The connection is preserved. |
| `limitations` | array of object | no | `[]` | Channel limitation declarations for explicit reporting of known mapping gaps, see below |
| `metallic_model` | object | no | — | Joint metallic model, see [Joint Metallic Model](#metallic-model) |

Fields outside this table are not consumed; do not add keys without a consumer.

### Attribute Mapping Sections

<a id="material-sections"></a>

Every top-level object other than `material` is an attribute mapping section. Conventional section names match common attribute groups: `base`, `specular`, `transmission`, `geometry`, `subsurface`, `coat`, `fuzz`, `emission`; `displacement` is a dedicated configuration block. Inside an attribute mapping section:

| Form | Type | Meaning |
|---|---|---|
| `"commonAttr": "MayaAttr"` | string | Maps the common attribute to a native attribute on the material node |
| `"commonAttr": ""` | string | Explicitly unsupported; conversion skips it and Config Validation logs SKIP |
| Omit the key or whole section | — | Equivalent to unsupported/no mapping |
| Non-string value | other | Offline validation reports ERROR; the loader does not treat it as an attribute mapping |

The following keys inside a section are section configuration rather than common attribute mappings and are not stored in the attribute map by the loader: `node_type`, `file_source`, `lyr_src`, `output`, `prerequisites`; the `displacement` section additionally allows the `vector_inputs` array.

### Prerequisites

<a id="material-prerequisites"></a>

Prerequisite format is `{ "label": { "attribute": "nativeAttr", "value": value } }`; `value` may be a scalar or an array (arrays are written splatted as multiple components). An empty `attribute` or `null` `value` logs DEBUG and is skipped at runtime, not treated as failure.

| Location | Key | Path and timing | Failure impact |
|---|---|---|---|
| `material.prerequisites` | any descriptive label | After target material creation, before transfer in conversion; after material node creation in Builder | Critical failure aborting that material in conversion; Builder build failure and abort with error in log and build result |
| `prerequisites` inside an attribute section | common attribute name | Conversion only, when that common attribute is transferred and both source and target have non-empty mappings | Critical failure aborting that material |
| `material.builder_prerequisites` | common attribute name | Builder only, while building the corresponding color/scalar/joint metallic channel | Non-critical; logs WARN and appends to build `issues`, build continues |

### `invert`: Source Attribute Inversion

<a id="material-invert"></a>

Some source renderers store roughness as glossiness (the inverse) and use a toggle attribute to select the meaning. `material.invert` makes conversion invert the source value of a listed common attribute by `1 - x` before transfer. The following excerpt sits inside the top-level object of `config/material/<NodeType>.json`, across the `material` and attribute mapping sections (relevant parts only):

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

| Specification | Type | Meaning |
|---|---|---|
| `true` | boolean | Always invert that common attribute |
| `{ "attribute": string, "value": scalar/array }` | object | Invert only when the source material's `attribute` currently equals `value`; direct equality comparison |
| Other/missing keys | — | Invalid declaration logs WARN and ignores inversion for that channel |

- Only takes effect for common attributes with a non-empty mapping in the source material's attribute table; declarations for unmapped attributes log DEBUG and are ignored.
- If reading the toggle attribute fails, conversion logs WARN and conservatively assumes inversion.
- Constant numbers are computed as `1 - x`.
- With V-Ray `useRoughness=0`, reflection, coat and sheen glossiness constants use `1 - x`. Each connected channel gets a `reverse` immediately before its target plug. Roughness mode passes through, and diffuse roughness is never inverted.The final scalar from the transferred texture, ramp or CC goes through `inputX` and `outputX`. The converter leaves `file.invert` unchanged and reports creation or wiring failures via WARN and `issues`.

### `fold_weight`: Weight Folding Declaration

<a id="material-fold-weight"></a>

Declares that a material stores a color combined with its paired weight in the color attribute (no separate weight attribute). Each entry is a common color attribute name:

- It must have exactly one paired weight attribute in `common.json` `color_weight_pairs`; both color and weight must be declared common attributes.
- The material must directly map the color attribute (non-empty), and the paired weight attribute must not have a non-empty mapping; the same weight cannot be folded twice.
- Leaving the weight mapping empty alone does not enable folding; `fold_weight` must be declared explicitly for weight rules to apply.

| Source material representation | Target material representation | Conversion behavior |
|---|---|---|
| Separate color and weight | Folded | Computes and transfers color × weight; static constants multiply directly, zero weight outputs black; no `multiplyDivide` or other helper node is created. A connected color passes through unchanged only when its effective weight (including any `emission_scale` multiplier) equals 1; otherwise the usable color is retained and a WARN issue reports the unfolded weight, multiplier, or lost dynamic driver |
| Folded | Separate color and weight | Color transfers normally; target weight derives from source color: missing color data or static pure black → `0`; connected or constant non-black → `1`; emission channels also apply the `emission_scale` multiplier (see [conversion reference](CONVERSION.md#emission)) |
| Same on both sides | Same as source | Direct transfer through normal mapping; emission multiplier `D_target / D_source` is still applied once |

### `emission_scale`: Emission Divisor Declaration

<a id="material-emission-scale"></a>

`material.emission_scale` declares the native emission divisor `D` required to produce one unit of linear emitted intensity. An independent-weight material emits `E = C × W / D`; a folded material (`fold_weight`) emits `E = C / D`; conversion applies `f = D_target / D_source` once. Renderer-specific node names, attribute names, and numeric values stay in material JSON; Python contains no hardcoded renderer names or divisors. Omitting the field means fixed `1`.

| Form | Required fields | Meaning |
|---|---|---|
| Positive number | — | Fixed positive finite divisor; omitted means `1` |
| `{"kind": "number", ...}` | `node`, `node_type`, `attribute`, `default` | Reads a numeric attribute (`float`/`double`/`long`/`short`/`byte`); `default` is the validated default divisor when the settings node does not exist |
| `{"kind": "switch", ...}` | Above fields plus `when_true`, `when_false` | Reads a boolean attribute and selects one of two positive divisors; `default` must equal `when_true` or `when_false` and is used only when the node does not exist |

Offline structural validation rejects non-finite values, zero or negative divisors, booleans/strings, missing `node`/`node_type`/`attribute`/`default`, incomplete switch mappings (missing `when_true`, `when_false`, or `default`), a `default` outside the two switch divisors, and unknown fields. `ConfigValidator` checks attribute existence and type (numeric or boolean) on `node_type` via `attributeQuery(attribute, type=node_type, ...)` without requiring a settings node in the scene.

Built-in declarations:

| Material | Declaration | Scene read and validated default |
|---|---|---|
| `aiOpenPBRSurface` | `kind: "number"` | `defaultArnoldRenderOptions.nitsPerUnit` (`aiOptions`); default `1000` when the node is missing |
| `RedshiftOpenPBRMaterial` | `kind: "switch"` | `redshiftOptions.enableUnits` (`RedshiftOptions`); `1000` off, `683` on; default `683` when the node is missing |
| Other materials | Omitted | Fixed `1` |

Conversion reads current scene values for source and target only as needed; a missing settings node uses the validated default and logs its source; an existing node whose query/read fails, is missing the attribute, or has an invalid value skips that material's unreliable emission writes with WARN and a material `issues` entry instead of passing through wrong values. The converter never initializes renderer settings nodes or switches global units. Each batch shares one lazy settings snapshot (each setting read once), standalone conversions read fresh, and the snapshot is cleared on completion or exception; see the [conversion reference](CONVERSION.md#emission).

### `limitations`: Limitation Declarations

<a id="material-limitations"></a>

Turns known mapping gaps into readable WARN issues in conversion results and suppresses duplicate "no target mapping" reports for attributes already covered by the declaration. The following excerpt sits inside the top-level object of `config/material/<NodeType>.json`, across the `material` and `subsurface` sections (only `subsurfaceWeight` is mapped because `active_when` requires it; the listed limited attributes stay unmapped):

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

| Field | Type | Required | Rule |
|---|---|---|---|
| `channel` | string | yes | Must be a group name in `common.json`; at most one limitation per channel per material |
| `attributes` | array of string | yes | Non-empty, no duplicates; each must belong to that channel group and be unmapped in this material (including not folded by `fold_weight`) |
| `active_when` | string | yes | Must be a common attribute with a non-empty mapping in this material; used as the control deciding whether the limitation is active |
| `message` | string | yes | Non-empty explanatory text appended to log and issue |

Conversion compares source and target mappings: it emits a limitation notice only when one side lacks listed attributes while the other has mappings. The limitation is active when the `active_when` source attribute is connected, non-zero, or any limited source attribute is connected; then it logs WARN and enters `issues`. When inactive it logs INFO, only once per notice in batch mode. The text includes conversion direction, channel, missing attributes, and `message`.

### Full Template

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
## 5. Joint Metallic Model

`material.metallic_model` lets a material without a direct metallic input (or using a different metalness workflow) describe its metallic approximation model with configuration parameters. When either the source or target declares this field, `metallic` no longer goes through ordinary attribute transfer; instead it enters the joint approximation path together with `baseColor` and `baseColorWeight`. Every renderer uses the same mechanism. The following excerpt sits inside the top-level object of `config/material/<NodeType>.json` (`baseColor` and `baseColorWeight` must be mapped, and `metallic` must not be mapped directly):

### Fields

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

| Field | Type | Required | Constraints and default | Meaning |
|---|---|---|---|---|
| `mode_attr` | string | yes | Valid simple identifier; all six attribute names must be distinct | Native mode switch attribute |
| `model_attr` | string | yes | Valid simple identifier; distinct | Native model selection attribute |
| `energy_attr` | string | yes | Valid simple identifier; distinct | Native energy compensation attribute |
| `face` | string | yes | Valid simple identifier; distinct | Front reflection input attribute |
| `edge` | string | yes | Valid simple identifier; distinct | Edge reflection input attribute (the model requires writing constant white) |
| `exponent` | string | yes | Valid simple identifier; distinct | Reflection exponent attribute |
| `mode_value` | integer | yes | Must be an integer | Value written to `mode_attr` |
| `model_value` | integer | yes | Must be an integer | Value written to `model_attr` |
| `energy_value` | number | yes | Finite number | Value written to `energy_attr` |
| `f0` | number | yes | Finite number in `[0, 1]` | Dielectric reflectance |
| `split` | number | yes | Finite number in `[0, 1]` | Texture-mean threshold selecting the exponent |
| `dielectric_power` | number | yes | Finite number, `> 0` | Dielectric-end exponent |
| `metal_power` | number | yes | Finite number, `> 0`, and must differ from `dielectric_power` | Metal-end exponent |
| `mixed_power` | number | yes | Finite number, `> 0` | Mixed exponent used for low-metalness texture means |

Unknown fields report ERROR. Declaring `metallic_model` also requires mapping constraints: both `baseColor` and `baseColorWeight` have non-empty mappings, and `metallic` is not directly mapped (absent or its mapping is empty string). If not, offline validation reports ERROR and the loader also skips the material with an ERROR log.

### Semantics

- **As target**: writes model constants (mode, model, energy, white edge), writes `baseColor` into diffuse color, writes `B × (1 - m)` into target `baseColorWeight`, `f0 × (1 - m) + C × m` into `face`, and `dielectric_power + (metal_power - dielectric_power) × m` into `exponent`. `m` is clamped to `[0, 1]`. Only target material attributes are written; no helper, arithmetic, or compensation nodes are created, and source `file` nodes and shared upstream attributes are not modified; every approximation, fallback, or precision loss logs a WARN issue.
- **Constant and textured inputs**: constant `metallic` is approximated directly by the formula. Metallic textures are read for a mean only when the PNG is static, non-interlaced, 1/8-bit grayscale or 8-bit RGB, the file and decoded scan lines are each at most 64 MiB, and total pixels do not exceed 4096×4096; sRGB is linearized before averaging with no color-space conversion. Only when the metallic plug is a verified Raw single-channel grayscale `file.outColorR` and `baseColorWeight` is constant 1 does the inverse-transparency path apply; otherwise it falls back to the constant mean formula and reports it. Modifying the texture requires reconversion to refresh statistics. The statistics cache belongs only to a single batch/conversion operation.
- **As source (reverse inference)**: reads the source material's native switches, edge color, exponent, front reflection, base color, and weight controls. Mode/model/energy must be constants matching configuration and the edge color must be constant white; otherwise it logs WARN and rejects inference. The exponent must fall inside the two exponent endpoints, then the face-color formula, base color, diffuse gain, and texture mean are cross-checked to recover `m` and weight. When inference is rejected or ambiguous it does not guess metallic values and only reports WARN issues; at `m = 1` weight is unobservable because diffuse gain is zero, so it restores weight 1 and warns.
- **Extra joint-path notices**: non-neutral `opacity`, `transmissionWeight`, and `coatWeight` warn that they are not equivalent in the target model; an upstream CC on `baseColorWeight` or `metallic` prevents approximation and is reported.
- **Builder**: when the material declares `metallic_model`, Builder builds `baseColor` and `metallic` textures and passes them to the same model; missing `metallic` input defaults to `m = 0`; the metallic texture drives the model through `file.outColorR`; channels consumed by the model skip ordinary direct mapping, and an unconsumed metallic texture is recorded as a build issue. When the model provides no separate `baseColorWeight` input, constant weight 1 is assumed.

---

<a id="bump-normal"></a>
## 6. Bump and Normal Configuration

`config/bumpNormal.json` consists of a top-level `common` defaults object and per-renderer-ID `bump` / `normal` sections (example: [`config/bumpNormal.json`](../../config/bumpNormal.json)). Source detection uses node type; target lookup uses `renderer`.

### Unified Fields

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

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `is_material_attribute` | boolean | no | `false` | `false`: standalone-node mode creating a dedicated bump/normal node; `true`: material-embedded mode writing target material attributes directly without creating a dedicated node |
| `node_type` | string | conditionally | `""` | Standalone node type; required when `is_material_attribute: false`; unused in embedded mode |
| `input` | string | conditionally | `""` | Input attribute receiving the upstream texture; required for standalone node mode; in embedded mode it is the material attribute name |
| `output` | string | conditionally | `""` | Output attribute connected to the material's `normal_bump` mapped attribute; required for standalone node mode; unused in embedded mode |
| `scale` | string | no | `""` | Strength attribute; conversion copies source strength, Builder writes `default_scale` |
| `is_normal` | string | no | `""` | Mode switch attribute; must be declared together with `is_normal_value`; declaring only one is ERROR |
| `is_normal_value` | scalar or non-empty scalar array | conditionally | — | Switch value(s) representing normal mode; an array means multiple values all mean normal, and write prefers the first element; an empty array is invalid |
| `normal_space` | object | no | `{}` (must be non-empty when declared) | `{space_name: switch_value}` where each value must be in this section's `is_normal_value` set; declaring it means the target can switch normal space to those spaces; omitted means tangent space only. Typically requires `is_normal` / `is_normal_value` |
| `file_source` | string | no | `"outColor"` | Texture node output attribute used for connections (Builder uses `file`); `common` usually sets `outAlpha` for bump and `outColor` for normal |
| `default_scale` | number | no | none (`common` may provide) | Strength written to `scale` when Builder creates the node; if omitted Builder does not write the attribute. Conversion does not use this field |
| `path` | string | no | `""` | Embedded texture path attribute (node stores the path itself, with no upstream connection); non-empty means handle as an embedded-path node |
| `extra_nodes` | array of object | no (`normal` section only) | `[]` | Additional node types sharing normal mode |

### `normal.extra_nodes[]`

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `node_type` | string | yes | — | Additional node type name, non-empty |
| `path` | string | yes | — | Embedded texture path attribute name on the node, non-empty |
| `output` | string | no | `""` | Node output attribute name |
| `scale` | string | no | `""` | Strength attribute name |
| `file_source` | string | no | inherits `normal.file_source` | Output attribute used after materializing a `file` node |

`extra_nodes` declares source node types that share normal mode but store the texture path in an embedded attribute. Reading a non-empty `path` makes conversion materialize a `file` node (reusing an existing `place2dTexture` or creating `p2d_{node}`, with `file` named `tex_{node}`) and follow the common normal path; UV or node attributes such as `repeats`/`wrap`/`uvSet`/`flipY` are not copied, and no color space is set; an empty `path` is skipped. Critical materialization failures such as creating the `file` node, writing the path, or connecting `place2dTexture` log ERROR and fail the entire material conversion; created nodes stay in the scene. `extra_nodes` currently serves source recognition and conversion; Builder uses only the main `bump` / `normal` sections.

### Three Node Patterns

<a id="bump-normal-modes"></a>

| Pattern | How it is distinguished | Configuration traits |
|---|---|---|
| Standalone nodes of different types | Node types directly distinguish bump from normal | `bump.node_type` differs from `normal.node_type`, both with `is_material_attribute: false` |
| Shared node type | Same node type distinguished by a switch attribute value | `bump.node_type == normal.node_type`, both sections declare `is_normal`; bump uses a value such as 0, normal uses a scalar or array excluding the bump value |
| Material-embedded attributes | No dedicated node; material attributes are read/written directly | `is_material_attribute: true`, `input` / `scale` point to material attributes, and normal mode switches through a material attribute |

Additional rules:

- The `common` section holds only fields that can be merged as section defaults (only keys missing from a renderer section are filled; no deep merge). Prefer writing all fields in a renderer section rather than relying on defaults. `common` itself is not validated as a renderer entry.
- An unregistered renderer section reports ERROR; a non-native renderer without a matching `renderer` material configuration reports ERROR; a native group may have a `bumpNormal.json` section without a material configuration.
- Reading a source bump/normal node searches all renderer configurations by actual node type (including `extra_nodes`), not limited to the source material's own renderer; shared-type nodes then use the switch value to determine bump/normal mode and normal space. A mapping without a space switch is treated as tangent space.
- When the target cannot represent source `object` normal space, it writes an available target mode and logs a WARN issue instead of silently degrading.
- Cross-renderer conversion names a newly created standalone bump/normal node `{source_node}_{renderer_short_name}{Bump|Nrm}`; same-renderer conversion reuses the existing node directly.
- Builder's `normal_bump` input channel builds in normal mode by default; scan/caller `channel_options` may select bump (a texture channel with `type: "bump"` produces that option). The target material must map `normal_bump` and the target renderer must have the corresponding section. Builder writes tangent mode, uses `default_scale` and `file_source`, and has no `extra_nodes` output path.

---

<a id="displacement-config"></a>
## 7. Displacement Configuration

Displacement configuration is a top-level `displacement` object in material JSON; the target configuration decides whether a material supports displacement and how Builder connects the displacement chain. The following excerpt sits under the top-level `displacement` key of `config/material/<NodeType>.json` (only the displacement configuration block is shown):

### Fields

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

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `node_type` | string | no | `""` | Target displacement node type name; `"displacementShader"` is the built-in native displacement node type identifier; empty means no target displacement node support |
| `displacementScale` | string | no | `""` | Attribute on the displacement node receiving strength |
| `displacementTexture` | string | no | `""` | Input attribute on the displacement node receiving the texture; conversion and Builder require both `node_type` and this field non-empty to consider target displacement configured |
| `file_source` | string | no | `"outAlpha"` | Output attribute of the `file` node used for displacement input; grayscale maps usually use `outAlpha` |
| `lyr_src` | string | no | `"outAlpha"` | Attribute on `layeredTexture` connected to the displacement node in Builder full-chain mode; color-accepting inputs usually use `outColor` |
| `output` | string | no | `"displacement"` | Output attribute of the displacement node connected to the SG displacement slot; conversion tries this first, then falls back to `outDisplacement`, `out`, `outColor` |
| `vector_inputs` | array of string | no | `[]` | Must be unique, valid simple identifiers; lists vector input attributes on the source displacement node for detecting unconvertible vector displacement |

### Behavior and Rules

- **Conversion direction**: displacement conversion runs only between different renderers; same-renderer conversion does not process displacement. Source displacement is read from each SG's source renderer displacement slot (`displacement_slot`, falling back to the standard slot when absent); if there is no connection, it also probes a direct displacement input on the source material using the attribute named by `displacementTexture`.
- **Native node type**: when `node_type: "displacementShader"` and the source is also `displacementShader`, if source and target slots agree no node is created (no-op); if the source displacement remains on a dedicated slot different from the target's, conversion logs a WARN issue and leaves the source displacement untouched. When only one side uses `displacementShader`, or another node type is configured, conversion creates the target displacement node via `shadingNode(asUtility=True)` and connects texture, strength, and output; Builder always creates a node of `node_type` via `shadingNode(asShader=True)` (including `displacementShader`). Config Validation logs INFO for `displacementShader` but still creates a temporary node to verify attributes.
- **Target without displacement configuration**: when target `node_type` or `displacementTexture` is empty, valid source displacement on an SG logs a WARN issue and is skipped rather than silently dropped.
- **Source read failures and vector displacement**: failure to query the source displacement slot or read texture input is critical; a source displacement node without a texture input is skipped; connected or non-zero values in `vector_inputs` log WARN issues (only scalar displacement is supported), and failure to read a vector attribute is critical.
- **Foreign upstream nodes**: if nodes matching the target renderer's foreign `native_patterns` appear upstream of the displacement texture, conversion logs a WARN issue and skips displacement transfer for that SG; history inspection failure is critical.
- **Node reuse and naming**: target displacement node is named `{source_material}_{renderer_short_name}Disp`. Multiple SGs sharing the same source texture plug and strength reuse one target displacement node.
- **Slots and transactions**: if the target SG displacement slot is already connected to an unrelated node, conversion fails critically before any SG rewiring (refuses to overwrite an unknown network). Preparation only creates and validates nodes without touching SGs; commit runs in the same SG transaction as the surface slot, and failures roll back only touched `(sg, slot)` pairs. Old displacement nodes are never deleted; only converted source displacement links on a different source slot are disconnected after the new link commits.
- **Builder path**: if target `node_type` or `displacementTexture` is empty (or target mappings such as `normal_bump` are missing), Builder records a build issue and skips the corresponding channel; full chain (`use_full_chain`) creates a 2-layer `layeredTexture`, connects `file_source` to `inputs[1].colorR/G/B`, then connects `lyr_src` to the displacement node's `displacementTexture`; direct mode uses `smart_connect` from `file_source` to displacement input; displacement node `output` connects to the SG displacement slot resolved from the registry with fallback to the standard slot.

---

<a id="cc-node-config"></a>
## 8. Color Correction Configuration

Color correction configuration lives in `config/colorCorrection/`: `common.json` declares the common parameter contract, and each `<node_type>.json` declares one Maya CC node's input/output, mode switches, parameter encoding/decoding, algorithms, and guards. The node filename must exactly equal `<node_type>.json`; there is no version field or legacy format compatibility.

### Conversion Model and Indexes

- **Source recognition**: looks up configuration in `cc_by_node_type` by Maya node type (including non-default source nodes with `default_target: false`); recognition traverses upstream history and input connections.
- **Target selection**: selects the unique `default_target: true` node configuration per target `renderer` in `cc_target_by_renderer`; conversion and Builder both use that default target. Each renderer has exactly one `default_target: true`.
- **Same renderer**: keeps the existing CC chain unchanged, with no replacement or rewiring.
- **Cross renderer**: any upstream CC at any depth (direct, through intermediate nodes, chained CC) is replaced in place by the target renderer's default CC. Target CC takes over the source input (transfers a connection if present, or reads constant RGB, copies it, and verifies by read-back) and redirects all downstream signal plugs of the source CC (including main output, `outAlpha`, component roles, and unselected materials sharing that CC). Intermediate nodes stay in place; old CC and old nodes are not deleted; no compensation or helper nodes are inserted. This operation rewrites the original network and affects other materials sharing the CC; save the scene before converting.
- **Batch and rollback**: shared source CCs in a batch are converted once and reused; each material has an independent CC edge transaction, and a failing material rolls back the CC connections rewritten for it and reports unrecovered items; the whole batch conversion is one undo step.
- **Output roles**: `output` is the main RGB output. Optional `output_roles` maps `red`/`green`/`blue`/`alpha` to distinct component attributes (also distinct from `output`). Source-side downstream signal plugs are resolved to roles from configuration; on the target side, if a non-empty `output_roles` is configured and the required role is missing, conversion fails critically before creating or rewriting the target CC (`output_role_missing`) instead of guessing or substituting an output. An absent or empty `output_roles` keeps legacy behavior: the target reuses the same-named output attribute.
- **Input mask**: optional `input_mask` names a scalar mask attribute; as a source, the mask must exist, be undriven, readable, and equal to 1, otherwise conversion fails critically before any target rewrite (`unsupported_mask`) without approximating or discarding the mask.
- **CC configuration missing/invalid**: if the whole directory fails validation or is missing, the loader logs ERROR and clears all CC indexes and common parameters; no CC node is recognized, and upstream connections are handled as ordinary attribute connections with no CC-specific issue. When the target renderer has no CC configuration: a direct CC with an upstream connection bypasses CC and connects the raw upstream input with WARN `target_cc_missing` (connection failure is critical); a direct CC with only a constant input fails critically (`bypass_input_missing`); a chain that cannot be safely bypassed keeps the source network untouched and is reported.

### Common Parameters `common.json`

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

Only the `parameters` object is allowed at top level (required).

| Field | Type | Required | Rule |
|---|---|---|---|
| `parameters.<name>` | object | yes | Parameter name non-empty; mapping `parameter` must reference a name declared here |
| `type` | string | yes | `rgb` or `float`; determines common value shape and allowed encodings |
| `neutral` | array/number/`null` | yes | `rgb` must be a three-finite-number array; `float` must be a finite number; only `contrast_pivot` allows `null` (no shared neutral value); missing is ERROR |
| `combine` | string | yes | `rgb` allows only `multiply` or `add`; `float` allows only `single` |

The seven built-in common parameters are `gain`, `offset`, `gamma`, `contrast`, `contrast_pivot`, `saturation`, and `hue`. Adding a common parameter requires extending codecs, mapping, validation, and tests first; a new JSON parameter does not automatically gain new semantics. The common Hue period is fixed at 360 degrees, and `common.json` must not declare a `period` field.

### Node Top-Level Fields `<node_type>.json`

<a id="cc-node-fields"></a>

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `node_type` | string | yes | — | Non-empty Maya node type name, must exactly match filename; unique across the CC directory |
| `renderer` | string | yes | — | Non-empty string; must be registered in `renderers.json`; a non-native renderer must also have a matching material configuration |
| `plugin` | string | yes | — | Non-empty plugin module name; Config Validation checks plugin loading and marks the whole group SKIP on failure |
| `default_target` | boolean | yes | — | Whether this is the renderer's default CC target; exactly one `true` per renderer; when `true`, `target_modes` must have at least one entry |
| `input` | string | yes | — | Non-empty CC main color input attribute name |
| `input_mask` | string | no | `""` | When present must be a non-empty string; scalar mask attribute name; a source mask that is not constant 1 blocks conversion critically |
| `output` | string | yes | — | Non-empty CC main RGB output attribute name |
| `output_roles` | object | no | `{}` | Keys only `red`/`green`/`blue`/`alpha`; values must be distinct valid simple-identifier attribute names different from `output`; absent or empty object keeps same-named output compatibility behavior |
| `target_modes` | array of string | yes | — | Target mode IDs allowed for writing, ordered by priority; no duplicates; must reference modes declared in this file that are not marked with `unsupported_reason`; non-empty when `default_target: true` |
| `modes` | array of object | yes | — | Mode array, containing at least the target modes; see below |

### Modes `modes[]` and `when`

<a id="cc-modes"></a>

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `id` | string | yes | — | Non-empty mode ID, unique within the file |
| `when` | array of object | yes | — | Condition array, may be `[]` for unconditional match; each item contains only `attribute` (non-empty switch attribute name) and `value` (boolean or finite number), both required |
| `unsupported_reason` | string | no | — | When present must be a non-empty string; marks the mode unsupported for writing and it cannot appear in `target_modes`; matching it as source logs WARN `unsupported_mode` and treats the source mode as unknown; `params` may be an empty array |
| `params` | array of object | yes | — | Parameter mapping array; empty array allowed |

Condition rules:

- The same `attribute` cannot repeat or conflict within one mode (both duplicate same-value and conflicting different-value conditions are ERROR).
- `when` conditions of different modes must be mutually exclusive: if two modes have identical shared-attribute conditions (or have no condition distinguishing them), offline validation reports an ambiguous-mode ERROR. A single mode may use unconditional `when: []`; with multiple modes at least one distinguishing condition attribute is required.
- Condition `value` type must match the native switch attribute: Config Validation checks bool, enum (index within enum count), integer, and float types.
- Source mode selection reads every switch attribute referenced in configuration; missing, driven, or unreadable switches log WARN (`switch_missing` / `switch_driven` / `switch_read_failed`), no match logs `no_mode_match`, multiple matches log `ambiguous_mode`; in these cases source parameters are not guessed, but target CC creation and wiring still proceed. Target mode configuration/selection/switch write/read-back verification failure is critical.

### Parameter Mappings `params[]`

<a id="cc-mappings"></a>

| Field | Type | Required | Default | Applicability and description |
|---|---|---|---|---|
| `parameter` | string | yes | — | Common parameter name; must be declared in `common.json` |
| `attribute` | string | yes | — | Native Maya attribute name, non-empty |
| `encoding` | string | yes | — | Encoding type determining native Maya attribute type and common parameter type; see the table below |
| `algorithm` | string | conditionally | — | Required only for `contrast` / `saturation` / `hue`; forbidden for other parameters; values in the algorithm table |
| `fixed_pivot` | number | no | — | Only valid for `contrast` with `algorithm: "linear"`, finite number; linear contrast must declare exactly one of `fixed_pivot` or a `contrast_pivot` mapping in the same mode (both or neither are ERROR) |
| `range` | array | no | — | `[min, max]` two-element array with null or finite endpoints and `min <= max`; declares encodable raw native range checked on encode and target read-back; Config Validation verifies it does not exceed Maya attribute hard bounds |
| `period` | number | conditionally | — | Required only for `hue_degrees`: finite and `> 0`, native units per 360-degree cycle; forbidden for other encodings |
| `center` | number | conditionally | — | Required only for `hue_degrees`: finite neutral raw value; forbidden for other encodings |
| `writable` | boolean | no | `true` | `false` means detection/report only: non-neutral source value logs WARN and does not enter common parameters; target side never writes this mapping |
| `accepts` | object | no | — | Supported value/combination guard, see below |
| `derived` | array of object | no | — | Non-empty derived output array encoded together with the main mapping into target native attributes; see below |
| `target_only` | boolean | no | `false` | When `true`, source side is fully skipped (not read or inferred) and used only during target encoding |

The field set is fixed: keys not listed above (including the forbidden `type`) are reported as unknown-field ERROR.

When multiple mappings for the same `parameter` appear in one mode, only parameters whose `common.json` `combine` is `multiply` or `add` are allowed (typically combining two source attributes into one common gain or offset); duplicate mappings for a `combine: "single"` parameter are ERROR.

### Encoding Types `encoding`

<a id="cc-encodings"></a>

Encoding types are centrally registered in `core/config/cc_encoding.py`; schema and loader share the table to derive native Maya type and common parameter type. Do not write `type`.

| `encoding` | Native Maya type | Common parameter type | Decode / encode semantics and constraints |
|---|---|---|---|
| `identity_rgb` | `float3` / `double3` | `rgb` | Direct per-component RGB mapping |
| `broadcast_float` | `float` / `double` | `rgb` | Scalar broadcast to `(v, v, v)`; encode requires all three RGB components equal within float32 tolerance |
| `pow2_stops` | `float` / `double` | `rgb` | Exposure stops: `gain = 2 ** stops`, `stops = log2(gain)`; requires uniform RGB and gain `> 0` |
| `identity_float` | `float` / `double` | `float` | Direct scalar mapping; Gamma and similar parameters require values `> 0` |
| `plus_one_float` | `float` / `double` | `float` | `common = raw + 1`, `raw = common - 1` |
| `scale2_float` | `float` / `double` | `float` | `common = raw × 2`, `raw = common / 2` |
| `hue_degrees` | `float` / `double` | `float` | Only `parameter: "hue"`; `degrees = (raw - center) × 360 / period`; must declare `period` and `center`; encoding selects the nearest-to-`center` period representative within `range`, reporting `hue_unreachable` if not representable |
| `uniform_rgb` | `float3` / `double3` | `rgb` | Native RGB components must be uniform (otherwise `rgb_not_uniform`); decodes to `(v, v, v)`; encoding requires a uniform value |
| `uniform_rgb_float` | `float3` / `double3` | `float` | Native RGB must be uniform; decodes to scalar `v`, encodes to `(v, v, v)`; `contrast_pivot` must be `> 0` |
| `power_contrast_rgb` | `float3` / `double3` | `float` | Normalized power-curve contrast; native is signed contrast (clamped to `[-1, 1]` and mapped to curve scale), requiring uniform RGB; only for `contrast` with `algorithm: "power"` |
| `power_contrast_float` | `float` / `double` | `float` | Normalized power-curve contrast scalar; only for `contrast` with `algorithm: "power"`; encoding requires contrast `> 0` |
| `hsv_hue_turns` | `float3` / `double3` | `float` | Only `parameter: "hue"`; shared HSV vector hue component (first component, in turns): `degrees = raw[0] × 360`, encodes to `(degrees/360, 1, 1)`; vector value component must stay neutral `1` |
| `hsv_saturation` | `float3` / `double3` | `float` | Only `parameter: "saturation"`; shared HSV vector saturation component (second component): decodes `raw[1]`, encodes to `(0, saturation, 1)`; vector value component must stay `1` |

Encoding and parameter type must match (for example, `broadcast_float` / `pow2_stops` apply only to `rgb` parameters; `hue_degrees` / `hsv_hue_turns` only to `hue`; `hsv_saturation` only to `saturation`); mismatch or unknown encoding reports ERROR. Target writes of `hsv_hue_turns` and `hsv_saturation` on the same vector attribute are merged into one vector operation preserving each neutral component.

### Algorithm `algorithm`

<a id="cc-algorithms"></a>

| Parameter | Allowed algorithms | Description |
|---|---|---|
| `contrast` | `linear`, `power` | `linear` requires a fixed or dynamic pivot (see `fixed_pivot` rules); `power` is a writable exact mapping only with the dedicated `power_contrast_rgb` / `power_contrast_float` encoding, otherwise approximate/detection-only |
| `saturation` | `hsv_scale`, `midpoint_scale`, `unknown` | `unknown` is detection/report only; `hsv_scale` and `midpoint_scale` use different desaturation references and cannot be written unless source and target algorithm families match |
| `hue` | `hsv_rotation`, `unknown` | `unknown` is detection/report only; `hsv_rotation` converts by degrees with `period`/`center`/`range` |

- Algorithm family (and `unknown`) must be identical and non-`unknown` on source and target to write; mismatch logs WARN `algorithm_mismatch`, target `unknown` logs `unsupported_algorithm`, skips that parameter but keeps other representable parameters and wiring.
- `writable: false` or `algorithm: "unknown"` classify as detection/report only (`not_writable` / `unsupported_algorithm`); generic `power` without a dedicated normalized encoding classifies as an approximate rule (`approximate_rule`) and is not written currently; only mappings with `power_contrast_rgb` / `power_contrast_float`, `algorithm: "power"`, and `writable: true` are exact writable.
- Linear contrast requires source pivot matching target `fixed_pivot` (otherwise `pivot_mismatch`), or a writable target `contrast_pivot` mapping; normalized power-curve contrast requires a positive pivot and other guards to pass. A parameter that is not writable or fails a guard only logs WARN and keeps usable wiring. Target mode selection prefers a `target_modes` entry that fully covers all non-neutral parameters; otherwise chooses the mode with the most representable parameters, ties broken by order.

### `accepts` Supported-Scope Guards

<a id="cc-accepts"></a>

`accepts` is a non-empty object with a fixed field set, declaring at least one of `range`, `values`, or `requires`:

| Field | Type | Meaning |
|---|---|---|
| `range` | `[min, max]` | Two-element array with null or finite endpoints and `min <= max`; evaluated against decoded common values; outside supported range reports `out_of_scope` |
| `values` | non-empty finite number array | Common value not in allowed list (float32 tolerance) reports `out_of_scope` |
| `requires` | object | `{parameter_name: [allowed_values]}`; parameter names must be declared in `common.json`, allowed-value arrays non-empty finite numbers; unsatisfied combination reports `unsupported_combination` |

- `accepts` judges **decoded common values**, not raw native values; it is independent of native `range` and Maya attribute hard bounds.
- Source-side guard failure: the parameter logs WARN and is removed from common parameters; a failed source parameter propagates to `requires` dependents, which are treated as unavailable (`unsupported_combination`) rather than as neutral or original values. Explicitly neutral parameters and missing source mappings with a contract neutral value still participate at that neutral value; parameters lacking a neutral value and missing do not satisfy dependencies. `contrast` and `contrast_pivot` guard interaction: a neutral contrast does not validate or write pivot; for non-neutral contrast, a failed dynamic pivot guard reports `contrast_pivot` and blocks contrast writing, and a failed contrast guard also removes the associated pivot without leaving an orphan pivot; `fixed_pivot` mappings do not require or validate a dynamic pivot mapping.
- Target-side guard failure: logs WARN, skips writing that parameter, and affects that mode's representable parameter set; other parameters and wiring continue. Guard failure reasons (`out_of_scope` for `range`/`values`, `unsupported_combination` for `requires`) participate in dependency checks and mode selection.

### `derived` Derived Outputs

<a id="cc-derived"></a>

`derived` is a non-empty array; each item allows only `parameter`, `attribute`, `encoding`, `range`, and `value` (no `type`):

| Field | Type | Required | Description |
|---|---|---|---|
| `attribute` | string | yes | Native attribute name on the target CC node, non-empty; unique within the same `derived` array |
| `encoding` | string | yes | `constant`, `power`, `shift_rgb`, or `parameter_copy` |
| `parameter` | string | conditionally | Required only for `power` and `parameter_copy`; must be a declared common parameter; forbidden in `constant` / `shift_rgb` |
| `value` | number | conditionally | Required only for `constant` and `shift_rgb`, finite number; forbidden in `power` / `parameter_copy` |
| `range` | `[min, max]` | no | Same `range` format as mappings, checked against derived output values and verified by Config Validation against native attribute hard bounds |

| `derived.encoding` | Native type | Behavior |
|---|---|---|
| `constant` | `float` | Writes constant `value` |
| `power` | `float` | Computes `common value of parameter ** current mapping common value`, e.g. gain compensation for a Gamma combination |
| `shift_rgb` | `rgb` | Computes current common RGB/scalar components plus `value` (generates a second endpoint); schema allows it only on a mapping with `encoding: "uniform_rgb"` and `parameter: "offset"` |
| `parameter_copy` | `float` | Copies another common parameter value into a scalar attribute (for linked pivot, etc.); schema allows it only on a mapping with `encoding: "power_contrast_float"` and `parameter: "contrast"`, and the rule `parameter` must be `contrast_pivot` |

- On the source side, mappings with `derived` rules still participate in reading and validate their linked derived attributes: `shift_rgb` expects the source attribute to match (e.g. second endpoint equals first endpoint plus `value`), and `parameter_copy` pivot attributes must be readable and positive; missing, driven, unreadable, or inconsistent derived attributes fail that parameter with a WARN issue.
- On the target side, `derived` outputs are encoded and written together with the main mapping; mappings marked `target_only: true` are not read as source (for example a target-only Gamma combination).
- A write/read-back failure in a derived parameter group of the same native target CC attempts recovery first; if recovery cannot be confirmed, critical `recovery_failed` blocks SG commit and rolls back that material's CC edge changes.

### Minimal Example

The following example uses the synthetic renderer identifier `example`; replace it with a registered renderer and real node/attribute names in actual use. The two modes are distinguished by mutually exclusive `contrastMode` values.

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

The next two standalone objects are single mapping examples placed inside a mode's `params[]` array:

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

### Steps to Extend or Add a CC Node Configuration

1. In Maya, load the plugin and create the target CC node; record the exact-case node type, plugin module name, color input/main output/component output plugs, mode switch attributes and values, and parameter native attribute names with types, neutral values, and hard bounds. Do not substitute UI panel labels for real attribute names.
2. Create `config/colorCorrection/<node_type>.json`, with filename exactly matching `node_type`; `renderer` uses a registered identifier matching the target material configuration. When several materials of one renderer share a CC node, one node file is enough.
3. Choose direction: if a default target already exists, set the added source node to `default_target: false`; write multiple modes of one node into the same file and distinguish them with mutually exclusive `when`; list writable modes in priority order in `target_modes`; for modes that cannot be safely written, fill `unsupported_reason` and omit them from `target_modes`.
4. Map common parameters for each mode: first use grayscale and color inputs to distinguish direct mapping, multiply/add, exposure stops, or HSV vector components; mark mappings writable only when confirmed representable and keep unverified or approximate mappings with `writable: false` for detection. If existing encodings and algorithms suffice, only JSON changes are needed; new encodings, algorithms, or common parameters require Python changes and tests.
5. Run the standalone CC validation, full Config Validation, and tests as described in [Validation](#validation), and compare passthrough, neutral, and non-neutral conversions with fixed inputs; see the [color correction specification](COLOR_CORRECTION.md) and verification report for methods.

<a id="cc-validation"></a>

**Standalone validation (CC directory only)**: checks CC directory existence, `common.json`, node fields, encoding/common parameter type matching, algorithms, ranges, `accepts`, `derived`, `target_modes`, and the unique `default_target` per renderer; it does not check registry membership, material cross references, `bumpNormal.json`, or actual Maya attributes/hard bounds. Any error rejects the entire CC configuration.

```shell
python -B -c "from material_convert.core.config.schema import validate_color_correction_files as check; errors = check(); print(*errors, sep='\n'); raise SystemExit(bool(errors))"
```

---

<a id="builder-config"></a>
## 9. Builder Configuration

`config/builder_naming.json` controls Material Builder / Batch Builder node names, quick-select-set names, `layeredTexture` initial values, and full-chain `ramp` stops (example: [`config/builder_naming.json`](../../config/builder_naming.json)).

### Fields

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

| Field | Type | Required | Default/constraint | Purpose |
|---|---|---|---|---|
| `default_name` | string | no (Builder UI initial name) | `"Material"` | Initial value of Builder name input |
| `qss_prefix` | string | Builder requires | `"QS_"` | Quick-select-set name prefix; actual name is `<qss_prefix><material_node>` |
| `prefix` | object | Builder requires | — | Node name prefix table; Builder reads `material`, `p2d`, `file`, `layered`, `ramp`, `cc`, `bump`, `nrm`, `disp` |
| `suffix` | object | Builder requires | — | Node name suffix table; missing keys act as empty string. Used keys include `color`, `rough`, `sss`, `metallic`, `opacity`, `emission`, `transmission`, `sheen`, `reflection`, `disp`; `bump` / `nrm` suffixes are listed in the file but current Builder bump/normal nodes use only prefixes, not suffixes |
| `layered_blend_modes` | array of integer | Builder requires (length must equal `layered_colors` when both exist) | — | Written by index to `layeredTexture.inputs[i].blendMode` |
| `layered_colors` | array of `[r, g, b]` | Builder requires | — | Written by index to `layeredTexture.inputs[i].color` (`double3`) |
| `ramp_stops` | array of `[position, [r, g, b]]` | recommended | With no valid entries falls back to `0.0` black → `1.0` white and records a build issue | Stops for full-chain scalar channel `ramp` in `colorEntryList[i].position` / `.color` |

- Builder node names are composed as `prefix[type] + material_base_name + suffix[channel]`; material nodes use `prefix.material`, `p2d` nodes use `prefix.p2d`, `file` nodes use `prefix.file`, and color channels and others append channel suffixes.
- `layered_blend_modes` and `layered_colors` write only existing indices: layers beyond configured array length keep Maya defaults; mismatched lengths report ERROR in offline validation.
- Invalid entries in `ramp_stops` are skipped with a build issue; if all entries are invalid it falls back to black→white with an issue; failing to write a stop also records a build issue rather than reporting success silently.
- Offline validation of `builder_naming.json` checks only file existence/JSON and equal length of `layered_colors`/`layered_blend_modes`; missing `prefix`/`suffix` keys cause a runtime error in Builder `create_node`.

### Builder Channels and Build Chains

<a id="builder-channels"></a>

Builder supports only the implemented channel strategies below; channel names are common attribute names:

| Input channel | Build method | Full chain (`use_full_chain: true`) | Other behavior |
|---|---|---|---|
| `baseColor` | `file` → target material color attribute (or target default CC + `layeredTexture`) | `file.outColor → CC.input`, `CC.output → layeredTexture.inputs[1].color`, `layeredTexture.outColor → material attr` | Requires non-empty target `baseColor` mapping; sets paired weight attribute to 1; applies this channel's `builder_prerequisites`, failures become build issues |
| `subsurfaceColor` | Same as color channel | Same as color channel | Same as above; suffix key `sss`, actual target CC still uses default target |
| `emissionColor` | Same | Same | Suffix `emission` |
| `transmissionColor` | Same | Same | Suffix `transmission` |
| `fuzzColor` | Same | Same | Suffix `sheen` |
| `specularColor` | Same | Same | Suffix `reflection` |
| `specularRoughness` | `file.outAlpha → material attr` (via `smart_connect` for type adaptation) | `file.outAlpha → ramp.vCoord`, `ramp.outAlpha → material attr` (stops from `ramp_stops`) | Supports `channel_options.specularRoughness.invert` (scanned Glossiness channel sets it, enabling `file.invert = 1`); applies `builder_prerequisites` |
| `metallic` | `file.outAlpha → material attr` | Always direct, not in full chain | With `metallic_model`, consumed by the joint model instead of direct connection |
| `opacity` | `file.outAlpha → material attr` | Always direct, not in full chain | Target `opacity` may be a color attribute; `smart_connect` falls back to a color output |
| `normal_bump` | Creates standalone bump/normal node or writes embedded material attributes | Not applicable | Mode defaults to normal, selectable with `channel_options.normal_bump.mode = "bump"`; uses target renderer `bumpNormal.json` section; missing section/mapping/target material `normal_bump` mapping becomes a build issue |
| `displacementTexture` | `file → displacement node → SG` | 2-layer `layeredTexture` bridge | Requires material `displacement.node_type` and `displacementTexture`; missing becomes a build issue |

- Unrecognized input channels record build issue `unsupported builder channel` and create no nodes; missing target mapping for a channel records `no target attribute mapping` issue.
- Builder reads material `material.prerequisites` and applies them after creating the target material; material-level prerequisite failure aborts that material's build and records the cause in the result; channel-level `builder_prerequisites` failure only warns.
- Builder-created `file` nodes are all created and connected to a shared `place2dTexture` for the material; `make_tex` is fixed to Maya `file` nodes and does not configure renderer-specific texture nodes yet. Scalar channels and displacement `file` nodes set `alphaIsLuminance = 1`; bump mode sets `alphaIsLuminance = 1` while normal mode does not; ordinary color channels do not set it.
- Toggling full chain vs. direct affects only channels marked in the table (color channel CC + layered chains, `specularRoughness` ramp chain, displacement layered chain); `metallic` and `opacity` are always direct.
- Each material build runs in a single undo chunk; with `use_qss`, all new nodes join the quick-select set and the new material is selected; Batch Builder's outer undo chunk merges with per-build chunks, isolates per-material failures, and returns `BuildResult` summaries (`built`, `issues`, `failures`).

---

<a id="texture-channels"></a>
## 10. Texture Channels Configuration

`config/texture_channels.json` is the shared channel definition for Batch Builder filename scanning and the Colorspace Name Driver (example: [`config/texture_channels.json`](../../config/texture_channels.json)).

### Structure and Fields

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

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `extensions` | array of string | yes (scanner) | `[]` | Dot-prefixed extension list compared lowercased; files outside the list are ignored (do not enter unparsed) |
| `ignore_keywords` | array of string | no | `[]` | Lowercase filename tokens; scanner skips files containing them (treated as artwork/preview, entering neither material groups nor unparsed). Applies only to Batch Builder scanner, not the Colorspace Name Driver |
| `channels` | object | yes | — | Keys are channel display/option names; values must be objects; empty `channels` is valid for validation/scanner but matches no channel |
| `channels.<name>.aliases` | array of string | yes (effective channel) | `[]` | Filename aliases; matched after lowercasing and removing `-` and spaces; empty list matches nothing |
| `channels.<name>.common_attr` | string | yes | — | Non-empty common attribute name; must be declared in `material/common.json`, otherwise offline validation reports ERROR |
| `channels.<name>.type` | string | yes (recommended) | — | Channel category; scanner derives options: `normal` / `bump` set `options.mode`, other types have no mode; Colorspace Name Driver maps it to role: `color` → `srgb`, all other types (`float`, `normal`, `bump`, `displacement`) → `raw`; Builder UI groups by it: `color` is Color, `float` is Scalar, `normal`/`bump`/`displacement` are Geometry, unknown is Other |
| `channels.<name>.priority` | integer | no | `0` | Priority when a material/channel has multiple candidates, higher wins (e.g. Roughness over Glossiness, Normal over Bump) |
| `channels.<name>.invert` | boolean | no | `false` | When matched, sets `invert: true` in candidate `options`; Builder enables `file.invert` only for the `specularRoughness` scalar channel (Glossiness inverted to Roughness) |

### Filename Matching Rules

<a id="texture-matching"></a>

1. **Normalization**: lowercase the file stem after extension removal, turning `-`, space, `(`, `)` into underscores; aliases are also lowercased with `-` and spaces removed. Short aliases match complete underscore-delimited tokens only (e.g. `col` does not match `school`).
2. **Match priority**: longest alias first. Match exact token first; then `alias + digits` or `alias + digits + k` (`nrm16` → `nrm`, `rough4k` → `rough`, `s050` → `s`); aliases of at least 4 characters may also match across underscores at non-alphanumeric boundaries (`met_allic` → `metallic`).
3. **All matches strip the material name**: every matched channel marker is stripped from the material name; `(` / `)` are separators too.
4. **Set-wide common keywords**: a directory with at least 3 files where an alias token appears in at least 60% of files (e.g. every file ends in `_METALNESS`) treats that token as a set-wide suffix, not single-file channel evidence, and strips it from the material name. Only alias tokens participate; asset names are never stripped. If no file can resolve a channel after ignoring common tokens, the scanner reruns that directory with only session `Ignore` tokens.
5. **Duplicate channel resolution**: multiple candidates for the same `common_attr` in one material group are compared by `(bit depth/resolution, priority, filename order)`: higher bit depth/resolution wins, then higher `priority`, then lexicographically earlier filename stays. Bit depth/resolution are parsed from filename markers (`nrm16`, `16bit`, `2K`, etc.; bare `_16` defaults to asset number unless explicitly declared via Batch Builder Standalone bit-depth tokens); image pixels and headers are not read. Dropped candidates enter `conflicts`.
6. **Material name grouping**: after stripping matched markers and common tokens, the base name is the material name; empty falls back to `Material`. Recursive scans evaluate common tokens per subdirectory before merging; Batch Builder also offers separate-by-directory and grouping resolution variants as scan options, not config fields.
7. **Ignore words**: `ignore_keywords` matches normalized complete tokens only; matching files are skipped without entering `unparsed`. Do not add words like `page` casually.

### Session-Level Custom Channel Names and Ignore Tokens

<a id="texture-session-overrides"></a>

The Batch Builder **Custom Channel Names** panel (collapsed by default, never persisted) applies through `ConfigLoader.set_session_overrides(aliases, ignores)`, shared by Colorspace and Batch Builder through the same `ConfigLoader`:

| Panel syntax | Effect |
|---|---|
| `BaseColor = d, skin` | **Replaces** the alias list configured for that channel in `texture_channels.json`; channel names case-insensitive, comma-separated, extra spaces/trailing commas ignored |
| `BaseColor =` (empty) | Channel keeps aliases from JSON configuration |
| `Ignore = g, metalness` | Extra tokens never read as channel markers and stripped from material names; combined with automatic set-wide common keyword detection |
| `# ...` | Whole-line or trailing comment |

- Session aliases replace existing channels only and do not add new channels; unknown channel names are reported but not applied. Session overrides take effect when Scan Directory rebuilds the scanner; Colorspace rebuilds its Name Driver before each scan, so both pages make consistent decisions.
- Single letters `d`/`b`/`s`/`g` and similar have no built-in alias table; once entered in the panel they are ordinary aliases (can match anywhere, supporting letter+number), but also have no built-in false-positive protection and need `Ignore` for ambiguous tokens.
- The offline schema currently validates only that `texture_channels.json` exists, channel entries are objects, and `common_attr` is present and a declared common attribute; `aliases`, `type`, `priority`, `invert`, `extensions`, and `ignore_keywords` are consumed at runtime and should be verified with scan tests and manual checks after edits.

---

<a id="colorspace-config"></a>
## 11. Colorspace Configuration

`config/colorSpace.json` provides the two mappings needed by Colorspace tab auto-matching: internal roles matched from filenames/downstream channels, and alias candidates from internal roles to Maya's actually available color space names (example: [`config/colorSpace.json`](../../config/colorSpace.json)).

### Fields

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

| Field | Type | Required | Default | Description |
|---|---|---|---|---|
| `commonAttributeRoles` | object | yes (auto-match) | — | Keys are internal roles (such as `srgb`, `raw`), values are arrays of common attribute name keywords; normalization lowercases and removes underscores and hyphens |
| `commonAttributeRoles.<role>` | array of string | yes | — | Lists common attribute names for that role; at load time it is expanded automatically: for every published material configuration, if a common attribute belongs to that role and its native attribute mapping is non-empty, the normalized native attribute name is appended to the role keyword list, so new renderers need no manual maintenance |
| `colorSpaces` | object | yes (resolution) | — | Keys are role names; every role must have an `aliases` array |
| `colorSpaces.<role>.aliases` | array of string | yes | — | Candidate Maya color-management input space names in order; exact case-sensitive names; resolver returns the first candidate present in current Maya `colorManagementPrefs(q=True, inputSpaceNames=True)`; if none is available the role cannot resolve and the match state becomes `INVALID`, with no silent fallback to another color space |

### Matching and Resolution Rules

<a id="colorspace-matching"></a>

- **Name Driver**: takes the `file` node basename, strips extension and normalizes it, then matches against `texture_channels.json` channel aliases (including session overrides) with exactly the same rules as Batch Builder (including the same-directory common alias token rule); matched channel `type` maps to role: `color` → `srgb`, all other types → `raw`; a filename matching channels of different roles gives `AMBIGUOUS`, no match gives `NO_MATCH`. Name Driver does not apply `ignore_keywords`/`extensions`.
- **Channel Driver**: BFS traces all downstream connections from the `file` node, recording target material attribute names at shader nodes; skips `file`/`place2dTexture` nodes and Maya default bookkeeping nodes (`defaultTextureList1`, etc.); trace depth limit is 4 and node budget is 1000. Normalized attribute names match `commonAttributeRoles` expanded keywords; one or more roles are collected; multiple conflicting roles give `AMBIGUOUS`. Truncated evidence (depth/budget/read errors) sets `evidence_complete = false`.
- **Combined state**: any driver `AMBIGUOUS` → `AMBIGUOUS`; both match the same role → use that role; both match different roles → `CONFLICT`; only one driver matches → use that role, except a channel-only match with incomplete evidence is downgraded to `AMBIGUOUS` (manual confirmation needed); neither matches → `UNMATCHED`; role cannot resolve to an available Maya color space → `INVALID`.
- **Apply**: only `MATCHED` results are ever auto-written to `file.colorSpace`; with revalidation enabled before Apply, matches are recomputed against the current scene and stale recommendations are counted as `stale` and not written; the whole apply operation uses one undo chunk. Manual color space assignment chooses from Maya's actual available input spaces and does not read matching configuration.
- **Common tokens**: an alias token shared by at least 60% and at least 3 scene `file` nodes in the same directory is treated as a set-wide suffix and not single-file filename evidence; if after ignoring it no filename in that directory resolves a role, only session `Ignore` tokens are used; explicit `Ignore` always wins. `Custom Channel Names` session overrides also affect Colorspace, and the Name Driver is rebuilt before every scan.
- The offline schema currently does not validate `colorSpace.json`; keep `commonAttributeRoles` and `colorSpaces` role names consistent and the structure as above, otherwise auto-matching produces `INVALID` or runtime read errors.

---

<a id="validation"></a>
## 12. Validation

<a id="offline-validation"></a>
### Offline Structural Validation (No Maya)

`schema.py` in `core/config` runs `run_all()` before any Maya node is created and reports filename plus field path. Config Validation runs it first and maps ERROR to ERROR and WARN to WARN.

| Scope | Checks |
|---|---|
| Renderer registry | File exists/JSON, top-level and field set, duplicate JSON keys, non-empty `renderers`, non-empty IDs not `common`, field types/defaults, non-empty `short_name`, strict booleans, slot identifiers and non-conflict, unique `native_patterns` identifiers; a broken registry does not cascade into unknown-renderer errors |
| Material files | Top-level object, `material` object, non-empty string `node_type` / `uiPanel_display_name` / `renderer`, registered non-native renderer, string `plugin`, object `invert`, duplicate `node_type`, `material.metallic_model` field set/types/range/required mappings, `material.emission_scale` fixed positive number / `number` / `switch` structure, non-finite or non-positive divisors and incomplete switch mappings, unique valid identifiers in `displacement.vector_inputs`, `fold_weight` references and mapping constraints, `limitations` channel/attributes/active condition/message, attribute sections as objects with string values (`vector_inputs` exception), section `prerequisites` object and required `attribute`/`value` with non-empty attribute name |
| Material cross references | Non-empty common attribute keys in attribute sections not declared in `material/common.json` are WARN; every `texture_channels.json` channel must be an object with a non-empty `common_attr` present in the common attribute set; non-native renderers in `bumpNormal.json` and CC must have a matching material configuration |
| `bumpNormal.json` | Top-level object, `common` object, renderer sections registered and objects, `bump`/`normal` section objects, boolean `is_material_attribute`, non-empty string `node_type`/`input`/`output` for standalone mode, optional string field types, `is_normal` and `is_normal_value` paired with non-empty value, `normal_space` non-empty object with values in switch value set, `extra_nodes` array of objects with non-empty `node_type`/`path` and optional `output`/`scale`/`file_source` strings |
| `colorCorrection/common.json` | Only top-level `parameters` object; non-empty parameter names, strict field set, `type` `rgb`/`float`, `combine` compatible with type, shape/finiteness of `neutral`, only `contrast_pivot` may use `null`; unknown fields such as `period` are ERROR |
| `colorCorrection/<node_type>.json` | Strict field set, `node_type` matches filename and is unique, registered `renderer`, non-empty `plugin`/`input`/`output`, non-empty `input_mask` if present, `output_roles` keys/attribute names unique and different from `output`, boolean `default_target` with exactly one `true` per `renderer` and at least one `target_modes`, `modes` structure, `when` condition types/duplicates/conflicts/mode exclusivity, non-empty `unsupported_reason` and exclusion from target modes, `params` mapping field set/declared parameter/type-compatible encoding/encoding-specific restrictions/`algorithm` domain/`fixed_pivot` only linear and exclusive with `contrast_pivot`/`range` format/`hue_degrees` `period` and `center`/boolean `writable` and `target_only`/`accepts` fields and numbers/`derived` encoding and field exclusivity and linked combinations/`target_modes` references and duplicates; any error rejects the whole directory |
| `builder_naming.json` | File exists/JSON; when `layered_colors` and `layered_blend_modes` are both arrays their lengths must match |
| `texture_channels.json` | File exists/JSON; channel objects and `common_attr` cross reference (above) |

**Files/fields currently outside offline schema**: `colorSpace.json`; `texture_channels.json` `extensions`/`ignore_keywords` and channel `aliases`/`type`/`priority`/`invert` shapes; `builder_naming.json` field shapes other than length mismatch; material-level `material.prerequisites` and `builder_prerequisites` shapes; unknown fields in material metadata. These are consumed by the loader and runtime; validate with runtime behavior and tests after edits.

<a id="maya-validation"></a>
### In-Maya Configuration Validation (Config Validation)

After restarting the tool, run `ConfigValidator.validate_all()` from **Log tab → Config Validation** in Maya:

1. Runs the full offline validation above.
2. Material validation: queries plugin via `pluginInfo` and attempts `loadPlugin` when not loaded; **if the plugin cannot load, that group is marked SKIP and skipped without ERROR/WARN**. Creates temporary material nodes (`shadingNode(..., asShader=True)`), checks every mapped attribute, metallic model attributes, material- and attribute-level `prerequisites`, `invert` toggle attributes, and `displacement` vector inputs, texture input, strength, output, `file_source` (temporary `file`) and `lyr_src` (temporary `layeredTexture`); `displacementShader` logs INFO but still creates a temporary node to verify attributes.
3. `bumpNormal.json` validation: creates temporary nodes per section (standalone nodes with `asUtility=True`, embedded mode on the corresponding material node), checks `scale`/`input`/`output`/`is_normal`, `file_source`, and `extra_nodes` `path`/`output`/`scale`/`file_source`; fields using `common` defaults log SKIP notices.
4. CC node validation: creates temporary utility nodes, verifies `input`/`output`/`input_mask`/`output_roles` attributes exist; checks mode condition attribute types (bool/enum/integer/float) and enum range; checks mapping and `derived` native attribute types (`rgb` expects `float3`/`double3`, `float` expects `float`/`double`) and whether declared ranges exceed Maya attribute hard min/max.
5. All temporary nodes are deleted in `finally`; results are summarized as OK / ERROR / WARN / SKIP / INFO into the log table.

A plugin-unavailable SKIP only means the plugin could not be verified in this environment; retest after installing the plugin. Config Validation does not replace standalone offline CC validation or runtime channel tests.

<a id="validation-commands"></a>
### Validation Commands and Workflow

Run from the source repository root:

```shell
python -m pytest tests/ -v
```

```shell
mayapy -m unittest discover -s tests/mayapy -t tests -v
```

- Pure Python tests (`tests/*.py`) run in CI and cover schema, loader, mapping, conversion, and Builder logic; Maya integration tests (`tests/mayapy/`) use real Maya nodes and available plugins, skipping unavailable plugin groups according to the environment.
- Before adding or modifying a node type, you may verify the type name temporarily in Maya (delete the temporary node immediately after verification):

```python
import maya.cmds as cmds
node = cmds.shadingNode("YourMaterialType", asShader=True)
cmds.delete(node)
```

- Finally reload the tool in Maya and run a real material conversion and build (covering attributes, bump/normal, CC, and displacement chains), checking WARN/issues and result states in the log. Common problems such as misspelled `node_type`, unregistered or native-group `renderer`, misspelled attribute names, wrong `normal_space` values, and mismatched CC `period`/`center`/`range` are reported by offline validation, Config Validation, or conversion logs respectively.

---

<a id="extension"></a>
## 13. Extensions

<a id="add-material"></a>
### Adding a Material Type

Within existing generic conversion capabilities, adding a material type only requires adding `config/material/<NodeType>.json`:

1. Confirm exact node type spelling and its plugin in Maya.
2. Create the JSON with required `node_type`, `uiPanel_display_name`, and a registered non-native `renderer`; add `plugin`, `short_name`, `output`, `prerequisites`, `invert`, `fold_weight`, `emission_scale`, `limitations`, `builder_prerequisites`, `metallic_model`, and attribute mapping sections as needed.
3. No Python registration is required; Builder dropdowns automatically include the material type.
4. If the material needs an ordinary Builder attribute channel strategy not implemented yet, Python changes and tests are still required; existing color/scalar/bump/displacement strategies can be reused directly.

<a id="add-renderer"></a>
### Adding a Renderer

Within existing generic capabilities (existing attributes, bump/normal mappings, CC codecs/algorithms, displacement, Maya `file` + `p2d` texture chains, implemented Builder channel strategies, configured metallic model), adding a renderer only requires JSON changes:

1. Add a renderer entry in `config/renderers.json` (at least `{}`, with `short_name`, `alpha_is_luminance`, `surface_slot`, `displacement_slot`, `native_patterns` as needed).
2. Add a material JSON in `config/material/` using that identifier in `material.renderer`, with attribute mappings, plugin, optional displacement, joint metallic model, and so on.
3. Add a same-named `renderer` section in `config/bumpNormal.json` as needed, and `<node_type>.json` in `config/colorCorrection/` with `default_target` set (the renderer's first node is `true`, others `false`).
4. Run offline schema, Config Validation, and tests; verify registry cross references, required material mappings, and unique CC default target. New Builder channel strategies, CC encodings/algorithms, or renderer-specific texture nodes require Python changes and tests.

<a id="add-cc-node"></a>
### Adding or Extending a CC Node

Follow [Steps to Extend or Add a CC Node Configuration](#cc-node-config): confirm real node attributes, create `<node_type>.json`, choose source/target direction and mutually exclusive `when` modes, only write verified encodings/algorithms/guards, then run standalone CC validation and full Config Validation. Adding a CC encoding or algorithm requires changes in `core/config/cc_encoding.py`, `schema.py`, `loader.py`, `core/conversion/cc_mapping.py` / `cc_algorithms.py`, and tests, and updates to this guide and the conversion specification.

<a id="add-texture-channel"></a>
### Extending Texture Channels, Colorspace, and Builder Naming

- **Channels/aliases**: edit `channels`, `aliases`, `type`, `priority`, and `invert` in `config/texture_channels.json`; `common_attr` must be an attribute declared in `common.json`. Prefer temporary Batch Builder `Custom Channel Names` session overrides for experimentation, then persist to JSON after confirmation.
- **Colorspace**: add actual available Maya input space names (exact match) to `colorSpaces.<role>.aliases` in `config/colorSpace.json`, and add common attribute names to `commonAttributeRoles` if needed; native attribute names expand automatically from material configuration. Refresh the Colorspace tab after edits and verify `MATCHED`/`INVALID` states.
- **Builder naming and initial values**: edit `prefix`/`suffix`/`qss_prefix`/`layered_*`/`ramp_stops` in `config/builder_naming.json`; new Builder channel strategies still require Python.

<a id="extension-checklist"></a>
### Post-Edit Checklist

- [ ] The target renderer is registered in `renderers.json` and not misused as a native group; slots, abbreviations, Alpha Is Luminance, and `native_patterns` are set as needed.
- [ ] Material JSON required fields are complete; attribute section keys exactly match `common.json`; unsupported entries use `""` or are omitted; `invert`, `prerequisites`, `builder_prerequisites`, `fold_weight`, `emission_scale`, `limitations`, and `metallic_model` match actual semantics.
- [ ] `displacement` `node_type`/`displacementTexture` and other fields match the target node; `vector_inputs` lists all vector inputs.
- [ ] `bumpNormal.json` bump/normal mode discrimination, shared-type switches, `normal_space`, `extra_nodes`, `file_source`, and Builder `default_scale` are verified.
- [ ] CC filename matches `node_type`; unique default target per renderer; modes mutually exclusive; encoding, algorithm, `range`, `accepts`, `derived`, `output_roles`, `input_mask` semantics verified; unsupported parameters explicitly marked with `writable: false` or `unsupported_reason`.
- [ ] `texture_channels.json`/`colorSpace.json`/`builder_naming.json` fields match consumer code; session overrides are not mistaken for persistent configuration.
- [ ] Offline validation (including standalone CC validation), Maya Config Validation (plugin-unavailable SKIP needs retesting in a capable environment), `pytest`, and local Maya integration tests all pass, plus at least one real conversion/build check inside Maya.
