# PBR Material Converter — Conversion Specification

**English** | [简体中文](CONVERSION_SPEC_zh.md)

## Overview

Converts materials between Arnold, Redshift, and V-Ray via a **universal PBR attribute format**.
All mappings are defined in `config/` JSON files with zero hardcoded attribute names in Python code.

**Conversion Flow:**

```
Source material attributes → [Source config] → Universal format → [Target config] → Target material attributes
```

**Supported Material Types:**

| Renderer | Material Type | Naming Suffix |
|---|---|---|
| Arnold | `aiStandardSurface` | `_aiStd` |
| Arnold | `aiOpenPBRSurface` | `_aiPBR` |
| Redshift | `RedshiftMaterial` | `_rsStd` |
| Redshift | `RedshiftOpenPBRMaterial` | `_rsPBR` |
| Redshift | `RedshiftStandardMaterial` | `_rsStdMat` |
| V-Ray | `VRayMtl` | `_vray` |

---

## 1. Main Material Attributes

### 1.1 Full Mapping Table

Columns: aiOpenPBR / aiStandardSurface / RedshiftMaterial / RedshiftOpenPBRMaterial / RedshiftStandardMaterial / VRayMtl
`-` indicates unsupported by that renderer.

| Universal Attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl |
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

> `*` VRayMtl's `reflectionGlossiness` / `coatGlossiness` / `sheenGlossiness` store **glossiness** (the `1 - x` of roughness). When the source material has `useRoughness=0` (glossiness mode) they are inverted as `1 - x` before transfer; with `useRoughness=1` the attribute already holds roughness and is not inverted. Declared in `config/material/VRayMtl.json` under `material.invert` (see 1.5). `roughness` (`roughnessAmount`) is a genuine roughness and is not inverted.

### 1.2 Attributes Skipped in Transfer Loop

These universal attributes are **not** processed in the main transfer loop — they are handled by dedicated modules:

| Attribute | Handler | Reason |
|---|---|---|
| `normal_bump` | `_convert_bump_normal()` | Requires bump/normal node creation or material attribute mapping |
| `displacementScale` | `_convert_displacement()` | Requires displacement node creation |
| `displacementTexture` | `_convert_displacement()` | Requires displacement node creation |

> Note: color correction (CC) is not a universal material attribute, so it is not in this table. CC is a chain of upstream nodes discovered and replaced in place by the CC converter; see Chapter 3.

### 1.3 Value Transfer Rules

- **V-Ray emission** uses `illumColor = emissionColor × emissionWeight`. A constant zero weight produces black even with a texture. A weight of one preserves the color input. Other static values are multiplied directly. A driven weight or a texture with a fractional weight uses a target-side `multiplyDivide`. Converting back preserves effective emission, but the original separate factors and any muted texture cannot be recovered from the color alone.
- **V-Ray SSS** transfers color and weight. The `VRayMtl` mapping omits `subsurfaceRadius` and `subsurfaceScale`, so conversions from V-Ray use the target defaults. Conversion logs this limitation even when scattering is off. An active or driven SSS weight or a connected unmapped radius or scale is reported as an issue on the result. The converter does not create a separate FastSSS material.
- **Texture connections**: Migrated via `_smart_connect()` — tries direct connection first, falls back to `outColor` then `outAlpha` for type incompatibility
- **Alpha Is Luminance** runs only after successful conversion, including any required SG rewiring. Whether it runs is controlled by the target renderer's `alpha_is_luminance` policy in `config/renderers.json` (default `true`; `false` logs DEBUG and skips before scanning, without adding an issue; the shipped config sets Redshift to `false`). When enabled, it scans target material connections using the **actual attribute names** from the target config and **recursively traces upstream** (through intermediate nodes like CC/ramp/layeredTexture/bump); if an `outAlpha` output is found in the chain, it automatically enables `alphaIsLuminance` on the source texture node (`opacity` channel is exempt to avoid enabling luminance on genuine alpha maps).
  - Each newly enabled node logs `INFO`. Nodes already enabled log `DEBUG`. Neither adds an issue. A failed write logs `WARN` and adds a non-critical issue. The material conversion still succeeds.
  - Changing a shared `file` node can affect other materials using its `outAlpha`.
  - In Maya 2024 tests, a locked attribute or an incoming connection prevented enabling an attribute set to false. The converter leaves locks and connections intact. An enabled attribute needs no write. Locking only the node still allowed writes to its unlocked attribute.
- **Numeric values**: Copied directly (float/int); **non-finite** values (NaN / Inf) are refused and recorded as an `issue` (Maya accepts NaN silently, producing render artefacts); if the target attribute is `float3`/`double3` (e.g., Arnold `opacity`/`subsurfaceRadius`, V-Ray `opacityMap`, Redshift `ms_radius`), the value is broadcast to all three channels `(v, v, v)`
- **Color values**: Copied directly (tuple/list, length >= 3); if target attribute is float, falls back to first channel value
- **Source inversion**: If the source config declares a common attribute under `material.invert`, it is inverted as `1 - x` — scalars in place; texture/CC connections get a Maya `reverse` node inserted on the edge into the target plug (source network untouched)
- **Failure classification**: critical vs. non-critical channel failures, rollback and result semantics are described in Chapter 5
- **Anisotropy sign is not mappable**: `specularAnisotropy` is unsigned `[0, 1]` on Arnold / RedshiftOpenPBR, while V-Ray / RedshiftMaterial allow `[-1, 1]` (negative stretches along the x/u axis). When the source is negative and the target unsigned the value cannot be mapped: it is handled as a non-critical failure (recorded in `issues`, `converted` stays True) and the direction is lost; `rotation` is not converted either
- **Connection chains**: cross-renderer conversion replaces upstream CC chains in place at any depth; see 3.1 and 3.9 for wiring redirection, shared-consumer impact, and the save-the-scene warning

### 1.4 Black Color Auto-Zeroing

When a source material color attribute value is `(0, 0, 0)` with **no texture connection**, the corresponding weight attribute is automatically set to 0 to prevent unintended channel activation:

| Color Attribute | Corresponding Weight |
|---|---|
| baseColor | baseColorWeight |
| specularColor | specularWeight |
| transmissionColor | transmissionWeight |
| subsurfaceColor | subsurfaceWeight |
| coatColor | coatWeight |
| fuzzColor | fuzzWeight |
| emissionColor | emissionWeight |

**Trigger conditions (all three must be met):**

1. Color value is pure black `(0, 0, 0)`
2. Color attribute has no texture connection (pure value, not a texture)
3. Corresponding weight value > 0

> Example: VRayMtl with `sheenColor=(0,0,0)` but `sheenColorAmount=1.0` — target material's `fuzzWeight` will be set to 0.

This processing runs before attribute transfer, regardless of target renderer.

> Color-weight pairings are defined in `config/material/common.json`'s `color_weight_pairs` array. Adding new pairs only requires modifying that JSON, no Python code changes.

### 1.5 Renderer-Specific Prerequisites

Automatically set on the **target material** before attribute transfer:

| Renderer | Prerequisite Attribute | Value |
|---|---|---|
| RedshiftMaterial | `refl_brdf` | `1` |
| RedshiftMaterial | `coat_brdf` | `1` |
| RedshiftMaterial (metallic) | `refl_fresnel_mode` | `2` |
| VRayMtl (roughness) | `useRoughness` | `1` |
| VRayMtl (default reflection) | `reflectionColor` | `[1, 1, 1]` |
| VRayMtl (subsurface) | `translucencyMode` | `6` (new SSS) |

> In V-Ray 7, `sssOn` is the **Legacy SSS** switch (that is its AE label, and the
> control is hidden in the default state), **not** a generic SSS toggle: turning it
> on switches to the legacy SSS implementation, where `translucencyAmount` is
> hidden/ignored (legacy uses `scatterCoeff` / `thickness` instead). The target
> therefore sets **only** `translucencyMode = 6` (new SSS) and leaves `sssOn` at
> its default off.

On the **source material** side, glossiness→roughness inversion is declared via `material.invert` (see 1.3): VRayMtl's `useRoughness` decides whether its glossiness attributes are interpreted as glossiness or roughness — the target is forced to `useRoughness=1`, while the source is inverted according to its actual value.

---

### 1.6 Weight and channel rules

Conversion reads the optional fields under `material`. The following excerpt comes from `config/material/VRayMtl.json`.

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

`fold_weight` lists common color keys. Each needs a unique partner in `common.json` → `color_weight_pairs`. Map the color and leave the weight unmapped. An empty mapping alone never enables folding.

| Source | Target | Transfer |
|---|---|---|
| Separate | Folded | Multiply the color by its weight as described in §1.3 |
| Folded | Separate | Copy the color. Set weight to 0 for a constant black color and 1 for a connected or nonblack color |
| Both use the same representation | Same as source | Transfer mapped inputs directly |

Each `limitations` entry names one common channel group. List only missing controls in `attributes` and a mapped control in `active_when`. Only differences between the two materials are reported. The log includes the direction, affected controls and configured `message`. Inactive limits produce one informational note per batch. Active or driven controls and connected inputs that would be lost produce a material warning. The schema rejects unknown references, duplicate declarations and contradictory mappings.

---

## 2. Bump/Normal Conversion

### 2.1 Conversion Flow

```
Source bump node → [Source config] → Universal format {scale, input_plug, is_normal} → [Target config] → Target bump node or material attribute
```

### 2.2 Renderer Configurations

| Renderer | Bump Mode | Bump Node | Normal Mode | Normal Node | Scale Attribute | Input Attribute |
|---|---|---|---|---|---|---|
| **Arnold** | Standalone | `aiBump2d` | Standalone | `aiNormalMap` | bump: `bumpHeight` / nrm: `strength` | bump: `bumpMap` / nrm: `input` |
| **Redshift** | Standalone | `RedshiftBumpMap` | Same node | `RedshiftBumpMap` | `scale` | `input` |
| **Maya** | Standalone | `bump2d` | Same node | `bump2d` | `bumpDepth` | `bumpValue` |
| **V-Ray** | Embedded | _none_ | Embedded | _none_ | `bumpMult` | `bumpMap` |

### 2.3 Mode Detection

- **Standalone different types** (Arnold): Node type directly determines mode (`aiBump2d` → bump, `aiNormalMap` → normal)
- **Shared type** (Redshift `RedshiftBumpMap`, Maya `bump2d`): Determined by `inputType` / `bumpInterp` attribute value (0=bump, 1=tangent-space normal, 2=object-space normal; both normal modes count as normal)
- **Embedded** (V-Ray): Determined by `bumpMapType` attribute value (0=bump, 1=tangent-space normal, 2=object-space normal; both normal modes count as normal)

### 2.4 Embedded ↔ Standalone Node Conversion

- **Embedded → Standalone**: Reads source material `bumpMap` input + `bumpMult` scale + `bumpMapType` mode. Creates target bump node with correct mode, connects to target material `normal_bump` attribute
- **Standalone → Embedded**: Reads source bump node input + scale + mode. Writes directly to target material's `bumpMap`/`bumpMult`/`bumpMapType`. Old bump node preserved (not deleted)
- **Standalone → Standalone**: Creates new target type bump node. Copies scale + input connection. Sets mode attribute. Connects to target material

### 2.5 Node Naming

New bump/normal node naming: `{source_node_name}_{renderer_short}{Bump|Nrm}` (the renderer abbreviation comes from `short_name` in `config/renderers.json`, falling back to the renderer ID; `material.short_name` is the converted-material suffix and is not used here).

- `bump_Material` → Redshift bump → `bump_Material_rsBump`
- `nrm_Material` → Arnold normal → `nrm_Material_aiNrm`

### 2.6 Cross-Renderer Bump Detection

Conversion reads bump/normal inputs through a read-only reader. It selects the mapping by the connected node type and, for shared types, the active mode. It can detect bump/normal nodes from **all** renderers, not limited to the source material type. A Maya `bump2d` node connected to an Arnold material is correctly detected and read using the Maya configuration.

### 2.7 Legacy Redshift Normal Map Compatibility

Besides `RedshiftBumpMap`, Redshift ships a deprecated `RedshiftNormalMap` (texture path embedded in `tex0`, output `outDisplacementVector`), declared via `redshift.normal.extra_nodes` in `config/bumpNormal.json`:

- Detected as normal mode (a mapping with an embedded path is judged normal directly)
- Collection materializes the embedded path: it reuses the legacy node's existing `place2dTexture` (or creates `p2d_{node}`) and builds a `file` node (`tex_{node}`, `fileTextureName = tex0`), using `file.<file_source>` as the generic `input_plug`; downstream logic is unchanged
- Same-renderer reuse resolves the source node's real `output` (`outDisplacementVector` for the legacy node) when reconnecting
- `repeats`/`wrap`/`uvSet`/`flipY`/`unbiasedNormalMap` are not transferred and no color space is set; an empty `tex0` creates no nodes and is treated as a skip
- **Critical materialization failures** (file creation, `fileTextureName` write, or any `place2dTexture -> file` connection) log ERROR and fail the whole conversion (never a silent skip); nodes created before the failure are left in the scene

---

<a id="cc"></a>

## 3. Color Correction Conversion

### 3.1 Understanding CC Conversion

Color correction (CC) is usually not a property on the material itself. Instead it is a chain of utility nodes placed upstream of a material input. For example:

```text
file → RedshiftColorCorrection → material baseColor
```

Each renderer has its own CC node, parameter units, and algorithms. Conversion does the following:

1. Find CC nodes upstream of the source material, including direct connections, chains through intermediate nodes, and serial CC chains.
2. Determine the source CC mode, read its parameters, and convert them to common parameters.
3. Create a native CC node for the target renderer, write representable parameters, and read them back.
4. Redirect the original wiring to the replacement CC, disconnect the old links, and keep the old node.

Conversion flow:

```text
find source CC → determine source mode → read and normalize parameters → select target mode
→ create target CC, write mode/parameters and read back → validate input → replace wiring in place
```

This is not a plain copy of parameter values: parameter meanings, units, and algorithms differ between renderers. Only parameters confirmed to be representable are written; unsupported values keep the representable part and report WARN. When the **source mode cannot be identified, read failure, driven switch, or unsupported mode** occurs, it is reported as WARN `issues`; parameters are not guessed and conversion continues to target-mode selection and target CC wiring. Failures in **target mode configuration/selection, target mode switch set/verify, node creation, CC input handling, critical wiring, and derived-parameter group recovery (`recovery_failed`)** are critical: that material fails and rolls back its CC edge changes (see Chapter 5).

> **Warning — save the scene first.** Cross-renderer in-place replacement changes the original network and affects unselected materials that share that CC.

### 3.2 Currently Configured CC Nodes

| Renderer | Node Type | Input / Output | Recognized modes (source) | Target mode(s) used |
|---|---|---|---|---|
| Maya | `colorCorrect` | `inColor` / `outColor` | `default` | `default` (all parameters detection-only) |
| Arnold | `aiColorCorrect` | `input` / `outColor` | `default` | `default` |
| Redshift | `RedshiftColorCorrection` | `input` / `outColor` | `default`, `updated` | creates `default` only |
| V-Ray | `VRayColorCorrection` | `texture_map` / `outColor` | `standard`, `advanced_gain`, `advanced_fstops` | `advanced_gain`, `standard` |

The table lists the node configurations shipped with this repository; it is not a fixed allow-list. Supported CC node types come from `config/colorCorrection/`: adding a CC node requires only adding `<node_type>.json` with its modes, parameter mappings, and default-target flag; no Python changes are required. Adding a **new renderer** requires registering it in `config/renderers.json` and adding its material and optional CC configs; under the existing CC mapping capabilities no Python changes are needed (a new CC codec or algorithm still requires Python and tests; see the scope note in [CC node configuration](CONFIG_GUIDE.md#cc-node-config)). See [CC node configuration](CONFIG_GUIDE.md#cc-node-config) for complete fields and steps.

Source-mode recognition and target-mode selection are separate: the source mode is matched exactly by the node's `when` conditions, while target mode is selected from `target_modes` by the capability/order rules in 3.8; a mode omitted from `target_modes` can still be recognized as a source mode (for example V-Ray `advanced_fstops`). Mode switches select which parameter semantics apply to a node. The converter never guesses a default.

- **Redshift:** with `xsiMode=false`, `updatedMode=false` is `default` and `updatedMode=true` is `updated`. In Maya, `updatedMode` has the label **Use HSV Conversion**. `xsiMode=true` currently does not match a supported mode.
- **V-Ray:** `lightness_mode=0` is `standard`; with `lightness_mode=1`, `adv_exposure_mode` selects `advanced_gain` (0), `advanced_fstops` (1), or `advanced_printer` (2, unsupported).
- **Maya / Arnold:** only a single `default` mode without switch conditions.
- Missing, driven, unreadable, ambiguous, or `unsupported_reason` mode switches report an unknown/unsupported source mode: WARN `issues` (`switch_missing` / `switch_driven` / `switch_read_failed` / `no_mode_match` / `ambiguous_mode` / `unsupported_mode`), no guessed source parameters, and target CC creation/wiring continues. Target mode configuration/selection or target mode switch set/readback/verification failure is critical (see 3.11).

### 3.3 Writable Scope by Renderer

The table describes what a target CC can write. “Detection/report only” means a non-neutral source value is not written to the target and produces a WARN.

| Renderer / Mode | Parameters written to target | Detection/report only |
|---|---|---|
| **Maya** `default` | none (`writable: false` for all) | `gain`, `offset`, `saturation`, `hue` |
| **Arnold** `default` | `gain`, `offset`, `gamma`, `contrast`, `contrast_pivot`, `saturation`, `hue` | values outside `accepts` ranges/combinations or algorithm mismatches |
| **Redshift** `default` | `gain` (`level`; no `range`/`accepts` guard in the current config) | `gamma`, `contrast`, `saturation`, `hue` |
| **Redshift** `updated` | `gain` (`level`, `accepts.range: [0, null]`); measured ranges of `saturation` and `gamma` | `contrast`, `hue`; out-of-range/unverified combinations |
| **V-Ray** `standard` | `offset`, `contrast`, `saturation`, `hue` (written only when the mode is selected and `range`/`accepts` and algorithm family are compatible) | `gain` (not mapped in this mode; reports `not_mapped`); out-of-range or algorithm-mismatched values |
| **V-Ray** `advanced_gain` | `gain`, `offset`, guarded `gamma` combination (writes `adv_contrast` / `adv_base` / `adv_brightness` via derived outputs) | `contrast`, `saturation`, `hue` |
| **V-Ray** `advanced_fstops` | source-side decoding only, not a target mode | — |
| **V-Ray** `advanced_printer` | unsupported | — |

Notes:

- Redshift targets create only the `default` mode. Desaturation and Gamma rules therefore apply only when converting from a Redshift `updated` source and are never written back to Redshift.
- The V-Ray `advanced_gain` Gamma mapping uses `adv_contrast`, so it cannot express another contrast operation on the same node; `advanced_fstops` is used only to read source parameters.
- `V-Ray standard` can write `saturation` (`midpoint_scale`) and `hue` (`hsv_rotation`) in config, but **whether a value is finally written** depends on target mode selection, `range`/`accepts`, and matching source/target algorithm families: the other built-in sources use `hsv_scale` or `unknown` for saturation, which mismatches `midpoint_scale`, so cross-renderer saturation still reports WARN (`algorithm_mismatch` / `unsupported_algorithm`). When both sides use `hsv_rotation` and the source value is writable (e.g. Arnold source → V-Ray `standard`), `hue` is written. `advanced_gain` and source-side-decoded `advanced_fstops` have `saturation`/`hue` as `writable: false`, detection/report-only; the ordinary `contrast` mapping in `advanced_gain` uses the `power` approximate algorithm and is not written either.
- Target modes are selected in `target_modes` order (see 3.8); a mode can be recognized as a source mode but omitted from `target_modes` (e.g. `advanced_fstops`), or not selected by the capability choice, so do not conflate the two.
- Unverified, detection-only mappings set `writable: false` (`algorithm: "unknown"` or `"power"` is also non-writable): non-neutral source values do not enter common parameters, and the target never writes those mappings.

### 3.4 Common Parameters and Neutral Values

The converter first translates source CC attributes into common parameters, then encodes them for the target renderer:

| Common parameter | Meaning | Neutral value (no color change) | Combination |
|---|---|---|---|
| `gain` | RGB brightness multiplier | `(1, 1, 1)` | duplicate mappings multiply |
| `offset` | RGB additive offset | `(0, 0, 0)` | duplicate mappings add |
| `gamma` | Tone/Gamma curve | `1` | single value |
| `contrast` | Contrast adjustment | `1` | single value |
| `contrast_pivot` | Gray level held fixed by contrast | no universal default | single value |
| `saturation` | Saturation multiplier | `1` | single value |
| `hue` | Hue offset in degrees | `0°` | single value |

Panel values and units differ between renderers: for example Redshift contrast has neutral value `0.5`, and V-Ray saturation uses a +1 offset encoding. Values are normalized on read and encoded back for the target. Neutral parameters are not written and are logged at DEBUG.

### 3.5 Typical Conversion Examples

All examples use a Redshift `updated` mode `RedshiftColorCorrection` as the source.

**Example 1: only Level (`gain`) is non-neutral**

```text
Level = 2.0
```

- Arnold: writes `multiply = 2` (other gain paths are reset to neutral, i.e. `exposure = 0`).
- V-Ray Advanced Gain: writes `adv_brightness = 2`.

**Example 2: Level + Saturation**

```text
Level = 2.0, Saturation = 0.7
```

- Arnold: writes `multiply = 2`, `saturation = 0.7`.
- V-Ray Advanced Gain: writes only `adv_brightness = 2` and logs WARN for Saturation (the V-Ray saturation mapping is unconfirmed; wiring and other representable parameters are kept).

**Example 3: Gamma + Level**

```text
Gamma = 1.5, Level = 1.25
```

- Arnold: writes `gamma = 1.5`, `multiply = 1.25`, `exposure = 0`.
- V-Ray Advanced Gain: writes the derived combination
  - `adv_contrast = 1.5`
  - `adv_base = 1`
  - `adv_brightness = 1.25 ** 1.5`

**Example 4: failed source Contrast blocks Arnold Gamma**

Redshift `updated` source values: `Level = 1.25`, `Gamma = 1.5`, `Saturation = 1.0`, `Hue = 0.0`. Arnold's current `gamma` mapping has `accepts.requires` including `contrast: [1.0]`.

| Source Contrast | Arnold Gamma behavior after conversion |
|---|---|
| Raw `0.5` (decodes to neutral common `1.0`) | Writes Gamma `1.5`. |
| Raw `0.2` (non-neutral and currently `writable: false`) | Gamma not written. |
| Read failure | Gamma not written. |
| Driven attribute | Gamma not written. |
| Declared attribute missing | Gamma not written. |

An explicitly failed Contrast cannot prove the required common value `1.0`, so target planning reports `unsupported_combination` for Gamma instead of falling back to a neutral value. The valid Gain `1.25` is preserved (`multiply = 1.25`, `exposure = 0`). Source-parameter failure and target-dependency failure may be reported as separate issues, and material conversion and valid wiring continue. This dependency comes from Arnold's current Gamma configuration; other target renderers follow their own `accepts.requires` rules. This example describes parameter-mapping and wiring behavior, not newly performed rendering validation.

### 3.6 Parameter Rules and Limits

**Basic rules**

- The source CC mode must match exactly one mode; unknown modes are not guessed. Missing, driven, unreadable, unmatched, ambiguous, or unsupported source modes report WARN `issues`, derive no source parameters, and still continue target-mode selection and wiring.
- Missing, driven, unreadable, malformed, non-finite, out-of-range, unrepresentable, or algorithm-mismatched parameters are reported item by item as WARN `issues`.
- Representable parameters are kept where possible; non-neutral values that cannot be represented are reported, never silently dropped.
- `accepts` limits verified values and cross-parameter combinations (including `contrast` / `contrast_pivot`) and is evaluated on decoded common values; source and target guards report non-critical WARN `issues` (`out_of_scope` / `unsupported_combination`) and keep other representable parameters and wiring. A mapping's native `range` constrains its raw attribute value, `accepts.range` guards the decoded common value, and Maya attribute hard bounds are a separate validation/write limit. A neutral contrast does not validate or write its pivot; for non-neutral contrast a dynamic pivot guard failure blocks the contrast write without orphaned related writes, and a contrast guard failure also removes the associated pivot. `fixed_pivot` uses a declared constant pivot and does not require or validate a dynamic pivot mapping.
- Non-neutral values on `writable: false` source mappings (and algorithms such as `unknown` / `power`) are reported and do not enter common parameters; the target never writes them.
- Attributes not declared in the configuration are never auto-reported.
- One target CC is created for a source CC shared across material channels; a source CC shared by multiple materials in one batch is converted once and reused.
- No CC compensation/helper nodes are inserted. `derived` outputs on the same target node are encoded with their owner mapping, with one gain path only. Mappings carrying `derived` themselves and `target_only` mappings are skipped on the source side.
- Target mode configuration/selection failure, target mode switch set/readback/verification failure, node creation, CC input handling, critical wiring failure, and derived-parameter recovery failure (`recovery_failed`) are critical and block the SG commit (see 3.11); ordinary target parameter write/readback/range failures are WARN `issues` only.

<a id="cc-parameter-availability"></a>

**Parameter availability for `accepts.requires`**

Source decoding produces usable common parameters and an unavailable-parameter set. A parameter explicitly failed on the source side is never reinterpreted as neutral during target planning. Dependency checks handle states as follows:

| Parameter state | `requires` dependency check |
|---|---|
| Explicitly neutral | Uses the common neutral value. |
| Undeclared by the source mode, with a contract neutral value | Neutral fallback is allowed. |
| No neutral value and parameter missing | Dependency is not satisfied. |
| Declared attribute missing | Unavailable. |
| Attribute read failure | Unavailable. |
| Driven attribute | Unavailable. |
| Non-neutral and `writable: false` | Unavailable. |
| Rejected by an `accepts` guard | Unavailable. |
| Other explicit decode or mapping failure | Unavailable. |

The unavailable state is passed from source decoding to target parameter planning. When a target `accepts.requires` references an explicitly failed source parameter, the dependency is not satisfied and reports `unsupported_combination` as a non-critical WARN issue; source-parameter failure and dependent-target failure may be reported as separate issues. Each candidate target mode is evaluated independently from the same source state, so failures do not leak between modes. Target parameters excluded by their own checks or because a required source parameter is unavailable are not counted in the mode's actual representable-parameter count, which can affect mode selection; other representable parameters, target CC creation and usable wiring remain.

When one common `gain` or `offset` maps from several native source attributes and only some contributions fail, the valid contributions are still combined and the merged result remains writable. The parameter is nevertheless marked unavailable: a target `accepts.requires` that references it reports `unsupported_combination`. A partial failure must neither discard valid merged contributions nor let an incomplete merge be accepted as a reliable dependency.

**Measured limits**

These limits come from tests against Redshift 2027.1.0 `updated` mode; they are not native Redshift attribute bounds:

- Saturation to Arnold supports only `S ∈ [0, 1]` (desaturation). `S > 1` and `S < 0` are unsupported.
- Gamma supports only `Gamma ∈ {1.5, 2}` with `Level ∈ {1, 1.25, 2}`, including neutral Level 1.
- Arnold's Gamma mapping requires other non-neutral parameters not to participate (e.g. with non-neutral Gamma and Saturation together, Gamma is not written; the representable Saturation / Level part is kept). V-Ray Advanced Gain's Gamma combination requires neutral `offset`.
- Contrast is not written to targets: Redshift contrast is nonlinear, and a linear contrast with a fixed slope cannot match black/white endpoints and midtones at once. No helper node is inserted; the converter reports WARN and keeps other representable parameters.
- V-Ray `advanced_gain` expresses Gamma through `adv_contrast`, so it cannot express a second contrast operation on the same node. `advanced_gain` / `advanced_fstops` treat `saturation` and `hue` as report-only (`writable: false`); `standard` has writable `saturation` and `hue`, but final writes depend on algorithm-family matching and `range`/`accepts` (see 3.3). `advanced_fstops` is source-side decoding only; Printer Lights mode is unsupported.
- Inputs with negative components are outside the mapping guarantee. Images are not read or scanned; unknown texture pixels are assumed nonnegative. Configuration-level guards vary by mapping: `accepts` is the supported value/combination guard, `range` declares the encodable raw-attribute range and Config Validation checks it against Maya's actual hard bounds, and `gamma <= 0` reports WARN (`gamma_non_positive`) during decoding. Redshift `updated` `gain` declares `accepts.range: [0, null]`, so `Level < 0` reports `out_of_scope` WARN; `updated` `S < 0` is likewise rejected by `accepts`, and other `writable: false` mappings report non-neutral values as at least not-writable WARN. Redshift `default` `level` declares no `range`/`accepts`, so the tool does not block negative values during source read/planning; a WARN appears only if a target mapping range or Maya's native attribute hard bound rejects the write. Do not assume every mode reports `Level < 0` first.
- The three-way color-chart acceptance limit is linear RGB absolute channel error ≤ `0.05` (24 ACEScg ColorChecker 2014 patches against Redshift 2027.1.0 `updated` mode). Full error tables, synthetic-board tests, historical and latest live-scene verification are in Chapter 7: [7.1 historical live-scene verification](#cc-live-verification), [7.2 latest live-scene verification](#cc-live-verification-current), and [7.3 three-way color-chart tests](#cc-results).

### 3.7 Hue Period, Center and Range

Common Hue is a **signed angle** with a fixed 360-degree period. Each Hue mapping declares its raw units per turn (`period`), neutral raw value (`center`), and hard range (`range`, endpoints may be null):

| Renderer | Attribute | `period` (raw units/turn) | `center` (neutral raw) | Hard range |
|---|---|---|---|---|
| **Maya** | `colorCorrect.hueShift` | 360 | 0 | `[0, +∞)` (soft max 360 is not a hard bound) |
| **Arnold** | `aiColorCorrect.hueShift` | 1 | 0 | none (soft `[-1, 1]` does not restrict writes) |
| **Redshift** | `RedshiftColorCorrection.hue` | 360 | 0 | `[0, 360]` |
| **V-Ray** | `hue_shift` | 360 | 0 | `[-180, 180]` |

- Decode: `degrees = (raw - center) × 360 / period`.
- Encode: `raw = center + degrees × period / 360`, then add/subtract integer target periods and choose the representative inside the target hard range nearest neutral (`center`). Without a hard range keep the converted value; if no representative fits, report unrepresentable and do not write.
- Unit conversion only; Redshift Hue is currently detection-only. `hue=90` → Arnold `hueShift=0.25`, V-Ray `hue_shift=90`; `hue=270` → Arnold `hueShift=0.75`, V-Ray `hue_shift=-90` (nearest-to-neutral representative).

### 3.8 Target Mode Selection and Write Order

**Target mode selection**

Target modes are selected in `target_modes` order: full coverage of all non-neutral parameters first, otherwise the mode representing the most parameters, keeping the earlier mode on ties. Algorithm families must match and must not be `unknown`; linear contrast requires pivot equality with a target `fixed_pivot` or a writable target `contrast_pivot`. This version writes no approximate rules, inserts no helper/compensation nodes, and performs no combination reordering. Mappings carrying `derived` themselves and `target_only` mappings are skipped on the source side (not read or inferred, so target-only mappings such as V-Ray Advanced Contrast are never misread as source Gamma); `derived` outputs (`constant` / `power`) on the same native target CC are encoded with their owner mapping, and `gain` remains represented once. Parameters failing algorithm-family, `range`, or `accepts` checks report WARN `issues`, are not written, and leave other representable parameters and usable wiring intact; failed parameters are excluded from the mode's representable set, and dependent `requires` checks see them as unavailable rather than raw or neutral values. Each candidate target mode is evaluated independently from the same source unavailable set, so failures do not leak between modes; the resulting representable-parameter count drives mode selection.

**Write order**

1. Create the target CC node.
2. Write target mode switches in `when` order and verify readback; failure is critical and blocks the SG commit.
3. Write representable non-neutral parameters and their `derived` outputs in `params` order. When one common parameter has multiple mappings, write the other paths to their raw neutral value first, then write the selected encoding; attributes emitted by another mapping's `derived` outputs are not written twice.
4. Read back with float32 tolerance and range checks; ordinary write/readback failures become WARN `issues` and do not abandon usable wiring.
5. Stage and verify the target CC input (connected input or constant RGB; see 3.9).
6. Redirect all downstream signal plugs to the replacement and disconnect the old replaced links (including the old CC input), retaining intermediate nodes and the old CC.
7. Wire the target material channel.

A failed material rolls back its CC edge changes; rollback failures are reported (see Chapter 5).

**Issue deduplication and caches**

- Issues are deduplicated within one material by `(source CC node, target renderer, parameter or switch, reason code)`.
- Messages include node, parameter/switch, raw value, attempted value, and reason; results are never parsed back from logs.
- At material start, `begin_material()` clears per-material issue state while keeping the batch reuse cache; `reset()` / `end_batch()` clears reuse and issue caches. A shared source CC is converted once per batch and its replacement is reused for later materials; a failed target CC never enters the reuse cache.

### 3.9 Upstream Detection and In-Place Replacement

**Detection**

- Direct connection: a material attribute connected directly to a CC node is detected immediately.
- Upstream search: `listHistory()` and upstream connection traversal scan the full upstream history at any depth, including intermediate nodes (`layeredTexture`, `ramp`, `multiplyDivide`, etc.) and serial CC chains.

**In-place replacement**

Cross-renderer conversion replaces every upstream CC node in place, regardless of chain depth or shared use.

1. Create a target CC for each source CC and transfer its input:
   - Source CC configured input has an upstream connection → connect that upstream to the target CC configured input.
   - No upstream connection → read the source constant input RGB (including black and Maya nested getAttr shapes), write it to the target CC input, and verify readback.
   - Connection queries are incoming-only and distinguish a failed query from an unconnected input; query or read/write/verify failures are critical.
2. Redirect all downstream signal plugs of the source CC to the new CC, including:
   - the source material;
   - unselected materials sharing that CC;
   - intermediate nodes and downstream branches;
   - exact output plugs such as `outAlpha`/components.
3. Disconnect the replaced old links (including the old CC input), keeping the old CC node and intermediate nodes.

- No intermediate or CC clones and no CC compensation/helper nodes are created.
- Serial CC chains are replaced link by link in order.
- Same-renderer conversion reuses the existing CC chain unchanged.
- A source CC shared across channels or a batch creates one target CC and reuses it; a source CC shared by multiple materials in one batch is converted only once.

<a id="cc-missing-config"></a>

**Degradation when CC configuration is missing**

| Case | Behavior |
|---|---|
| The whole `config/colorCorrection/` directory is missing, or CC config validation fails (load time) | `ConfigLoader` logs ERROR and rejects the whole CC directory (no partial index is published); source CCs are no longer recognized, and generic attribute transfer connects the upstream plug (the source CC output for a direct chain, or the intermediate node output for an indirect chain) to the target material attribute through `_smart_connect`; the source network is untouched and no CC-specific conversion issue is added (the config error was already reported at load/validation time). Likewise, an upstream CC node type absent from the loaded config stays in its original chain and passes its connection through generically. |
| Source CC is recognized and config is loaded, but the target renderer has no CC config: direct CC with an upstream input connection | Connect that raw upstream input plug directly to the target material attribute (bypassing CC); connection failure is critical and the material conversion fails; the source network is untouched. |
| Same, but direct CC has only a constant input (no upstream connection) | There is no raw input plug to fall back to; report critical (`no CC input to fall back to ...`), fail the material conversion, and leave the target material channel unwired; the constant is not copied to a nonexistent target CC. |
| Same, but an indirect chain with intermediate nodes (multi-hop) | Report a non-critical `unsupported` issue (`multi-hop CC chain through <node>`); leave the source network untouched and the target material channel unwired; the material still counts as converted with `with_issues`. |

> **Warning — save the scene first.** Cross-renderer in-place replacement changes the original network and affects unselected materials sharing the CC. Batch conversion runs in one Maya Undo chunk; if a material fails after rewriting CC edges, only that material's CC wiring is rolled back and rollback failures are reported, while earlier successful materials stay converted (see Chapter 5).

### 3.10 Node Naming

New CC node naming: `{source_CC_name}_{renderer_short}` (renderer abbreviation as in 2.5)

- `cc_test_color` → Redshift → `cc_test_color_rs`
- `CC_sofa_sss` → Arnold → `CC_sofa_sss_ai`

### 3.11 Failure Handling and Rollback

| Situation | Result |
|---|---|
| Supported conversion succeeds or parameters are neutral | DEBUG only, no issue, no WARN. |
| Unknown/unreadable/driven/unmatched/ambiguous/unsupported source mode; source parameter missing, driven, unreadable, malformed, non-finite, out-of-range, unverified, `writable: false`, or non-writable algorithm (`unsupported_algorithm` / `approximate_rule`); target mapping unrepresentable, algorithm-family mismatch, or `range`/`accepts` failure; ordinary target parameter write/readback/range failure | WARN and `issues`; keep other usable parameters and wiring. An unknown source mode writes no source parameters but still creates the target CC and wires it using `target_modes`; a successful material counts as `with_issues`. |
| Target mode configuration missing/no target mode (`mode_configuration_failed`), target mode switch write/readback/verify failure (`mode_switch_failed` / `mode_verify_failed`), node creation failure (`node_create_failed`), CC input query/read/write/verify/connect failure (`input_*`), or critical wiring failure (edge snapshot/redirect/old-input disconnect/output connect failure) | ERROR; material conversion fails and does not commit new shading-engine (SG) wiring; that material's CC edge changes roll back, and rollback failures are recorded in `rollback_failures` / `reason`. |
| Derived parameter group fails a write/readback and recovers | The individual parameter failure first reports a WARN `issue` and recovery is attempted; successful recovery logs INFO and keeps usable wiring; if recovery cannot be confirmed, report critical `recovery_failed`, fail the material conversion, roll back that material's CC edges, and block the SG commit. |

Do not conflate source-mode failures with target-mode failures: the former are WARN `issues` that do not block target CC creation/wiring; the latter (target mode configuration/switch/verification failure) are critical. A failed target CC node never enters the reuse cache. Full material failure classification and SG transactions are in Chapter 5.

V-Ray's Gamma, Base, and gain are validated together. If Base is locked but undriven and its readback value is correct, keep the warning and continue; if the linked write fails, try restoring plain brightness, and block the commit as `recovery_failed` if recovery cannot be confirmed.

### 3.12 Configuration Entry Points

The single source for CC configuration is `config/colorCorrection/`:

- `common.json` declares common parameters (`type` / `neutral` / `combine`; common Hue period is fixed at 360 degrees and has no `period` field). Other files are named by Maya `node_type` (must be `<node_type>.json`; no version field, no legacy single-file/dual-read compatibility) and each renderer has one unique `default_target`.
- The allowed field sets, `modes`/`target_modes`, `when`, `params`, all `encoding`/`algorithm` types, `fixed_pivot`, `range`, `period`/`center`, `writable`, `accepts`, `derived`, `target_only`, and `unsupported_reason` syntax and constraints are maintained centrally in [CC node configuration](CONFIG_GUIDE.md#cc-node-config); this spec does not duplicate them.
- Each mapping's native Maya attribute type and common parameter type are derived from `encoding` via the shared `core/config/cc_encoding.py` table; unknown encodings error instead of falling back. Parameter mappings and `derived` outputs must not write `type` (it is rejected as an unknown field). The loader passes the derived native `mapping.type` to `validator.py` to check actual Maya attribute types, enums, and hard ranges.
- Never hard-code CC renderer names, node types, or attribute names in Python, or maintain a CC type list in Python.

See [CC node configuration](CONFIG_GUIDE.md#cc-node-config) for complete fields, examples, and steps to add a node.

---

## 4. Displacement Conversion

### 4.1 Conversion Flow

```
Source SG.displacementShader → Read texture + scale via source config → Create target displacement node or native displacementShader → Connect to SG
```

### 4.2 Renderer Configurations

| Renderer | Displacement Node Type | Texture Attribute | Scale Attribute | Output Attribute |
|---|---|---|---|---|
| **Arnold** | Native `displacementShader` | `displacement` | `scale` | `displacement` |
| **Redshift** | `RedshiftDisplacement` | `texMap` | `scale` | `out` |
| **V-Ray** | Native `displacementShader` | `displacement` | `scale` | `displacement` |

### 4.3 Conversion Rules

| Source | Target | Behavior |
|---|---|---|
| Arnold | V-Ray | **Skip** — both use native `displacementShader` (node unchanged) |
| V-Ray | Arnold | **Skip** — both use native `displacementShader` |
| Any | Redshift | Create `RedshiftDisplacement` node, connect to SG |
| Redshift | Arnold | Read `RedshiftDisplacement` texMap + scale, create native `displacementShader`, connect to SG |
| Redshift | V-Ray | Read `RedshiftDisplacement` texMap + scale, create native `displacementShader`, connect to SG |

### 4.4 Output Attribute Adaptation

Different displacement nodes use different output attribute names. The converter tries connections in priority order:

1. `outDisplacement` (Arnold displacementShader)
2. `out` (RedshiftDisplacement)
3. `outColor` (fallback)

### 4.5 Node Naming

New displacement node naming: `{source_material_name}_{renderer_short}Disp` (renderer abbreviation as in 2.5)

- `M_sofa` → Redshift → `M_sofa_rsDisp`
- `M_sofa` → Arnold/V-Ray → `M_sofa_aiDisp` / `M_sofa_vrayDisp`

Arnold ↔ V-Ray conversion does not create displacement nodes (skipped).

### 4.6 Multi-Shading-Engine Displacement

Displacement lives on the **shading engine**, not on the material. When a
material feeds several shading engines, conversion now runs **per SG**: the
converter enumerates every `shadingEngine` fed by the source material and
converts displacement on each one. SGs that share the same source displacement
(same texture plug + scale) reuse a single target displacement node; SGs with
their own displacement each get their own converted node.

---

## 5. Transactions, Results and Failure Semantics

### 5.1 Conversion Result Model

- `material_convert/core/conversion/results.py`: each material produces one `ConversionResult` (`created` / `converted` / `wired` / `total_sgs` / `skipped` / `reason` / `sg_failures` / `restored` / `wired_before_rollback` / `rollback_failures`) + `summarize_results()`.
- `material_convert/core/builder/results.py`: Builder uses `BuildResult` (`material` / `new_material` / `built` / `reason` / `issues` / `failures`) + `summarize_build_results()`.
- All converters share `TransferOutcome` (`ok` / `issues` / `critical` / `unsupported`, `bool(outcome) == ok`); pure Python, unit-testable, shared by core and UI.

Status semantics:

- **`unwired`**: the material was created but all SG wiring failed (condition `total_sgs > 0 and wired == 0 and bool(sg_failures)`), so it counts as a failure — the scene still renders the old material, never a silent success. `summarize_results` checks it first; otherwise the batch log's `unwired` count would always be 0.
- Because any failure rolls back (transactional commit), `wired` is only `0` or `total_sgs`. `partial_wired` is a reserved model capability and currently unreachable; the pre-rollback successful count is reported through `wired_before_rollback`.
- Floating materials with `total_sgs == 0` do not count as failures.
- An SG enumeration failure (`_find_shading_engines` raises) aborts before creating the target material, sets `reason`, and counts as a failure.
- Materials already of the target type or explicitly skipped count as `skipped`, not failures.

### 5.2 Failure Classification

- **Critical channel failure** (prerequisites / CC chain / bump-normal / displacement): the whole material fails, sets `reason`, `converted=False`, and aborts conversion. CC critical failures include target mode configuration/selection failure, target mode switch set/readback/verify failure, node creation failure, critical wiring failure, CC input query/read/write/verify/connect failure, and derived-parameter group recovery failure (`recovery_failed`) (see 3.11).
- **Non-critical channel failure and explicit unsupported cases** (single attribute / emission / alphaIsLuminance / reverse / unsupported space or topology / unknown CC source mode or indirect chain without a target CC config / ordinary CC parameter write/readback failure): recorded in `ConversionResult.issues`; `converted` stays True and the summary counts `with_issues`; `convert_all` logs WARN.
- **Every failure stays visible**: no silent skips or silent success. Per-item attribute/parameter issues are written individually to `issues`; log messages include node, parameter/switch, raw value, attempted value, and reason.

### 5.3 ShadingEngine Wiring Transaction

1. Before commit, `_snapshot_sg_wiring()` records each SG's `surfaceShader` and `displacementShader` upstream and returns `(snapshot, unreadable)`.
2. With a complete snapshot, surface and displacement are committed in order. If any commit fails, `_restore_sg_wiring(snapshot, touched)` **rolls back only the SGs actually rewritten by this commit** (untouched SGs are not falsely restored). `result.restored` / `sg_failures` / `wired_before_rollback` report the recovery, `converted=False`; a locked slot that cannot be restored logs ERROR. Never leave a half-new, unreported scene.
3. An incomplete snapshot (any slot read failure) aborts before rewiring:
   - `reason` becomes `failed to snapshot shading engine wiring`;
   - unreadable slots are listed in `sg_failures`;
   - `wired=0`, `converted=False` (material created but never wired; the result counts as `unwired`);
   - the scene has zero changes, original SG wiring and texture luminance settings stay intact, and the new material remains in the scene.

### 5.4 CC Edge Transaction and Batch Handling

- Each material opens an independent CC edge transaction: if that material fails or the SG commit fails, the CC edges redirected by that material and the old CC inputs are restored.
- Rollback failures are recorded in `ConversionResult.rollback_failures` and `reason`, and logged as ERROR.
- Earlier successful materials in the same batch keep their conversions; the whole batch is wrapped in one Maya Undo chunk, so a single Ctrl+Z undoes the batch.
- Shared source CC reuse and cache lifetimes are described in 3.8; a failed target CC never enters the reuse cache.

### 5.5 Batch Conversion Flow

The UI supports converting multiple materials in a batch:

1. Select materials in Hypershade or objects in the viewport.
2. The tool automatically detects each material's renderer type.
3. Materials already of the target type are skipped.
4. Remaining materials are converted sequentially.
5. Newly created materials are selected after conversion.

`convert_all(..., on_progress=...)` reports per-material progress to the UI during the batch; the UI refreshes the progress bar while the batch runs instead of updating once after completion.

---

## 6. Basic Conventions and Compatibility

### 6.1 Node Creation & Hypershade Registration

All node types are created using `cmds.shadingNode()` to ensure automatic Hypershade registration:

| Node Type | shadingNode Mode |
|---|---|
| Material | `asShader=True` |
| Bump/Normal | `asUtility=True` |
| Color Correction | `asUtility=True` |
| Displacement | `asUtility=True` |

### 6.2 Old Node Handling

Converted **materials**, **bump/normal nodes**, **color correction nodes**, and **displacement nodes** are **preserved in the scene** and disconnected from shadingEngine — **not deleted**, for manual comparison or rollback.

### 6.3 Texture Connection Compatibility

All texture connections are handled via `_smart_connect()`, trying three connection methods in order:

1. **Direct**: `cmds.connectAttr(src_plug, dst_plug, force=True)`
2. **outColor**: `src_node.outColor → dst_plug` (resolves float → color type incompatibility)
3. **outAlpha**: `src_node.outAlpha → dst_plug` (resolves alpha → float type incompatibility)

---

## 7. Validation and Error Bounds

<a id="cc-live-verification"></a>

### 7.1 Historical Live-Scene Verification (before the new mappings)

2026-12-17, Maya 2024. Each target started separately from the original scene; the original file and ten references retained their hashes. Only RedshiftMaterial was tested; eight RedshiftStandardMaterial nodes were excluded. All 203/203 materials and SG connections succeeded for both Arnold and V-Ray; 53 source CCs were identified and 49 were used in this round, with 49/49 CC effective multipliers read back correctly and 0 conversion failures. All 49 former Arnold gain mis-mappings and 37 former V-Ray brightness overflows were resolved. These results verify parameters and connections, not overall image appearance. At that time 38 materials involved parameters not yet converted: 36 saturation, one contrast and one gamma; those new mappings had not yet been retested in the live scene in that round; see 7.2 for the 2026-12-19 latest live-scene retest.

The 46 Arnold and 41 V-Ray materials with issues included 36 saturation, one contrast and one gamma case per target. Alpha Is Luminance changed in memory on nine shared file nodes across eight materials for Arnold and three across three materials for V-Ray; sharing those textures can affect other connections using them.

Four gain references passed per target. Synthetic reference scenes are 64×64 full-frame flat planes; the Arnold synthetic reference scene disconnects the default `defaultArnoldRenderOptions.imagers` connection to disable the default imager/denoise post-processing, while V-Ray synthetic scenes are unchanged; runs require a new empty `--out-dir`. The full-scene previews showed magenta in Arnold and near-black output in V-Ray, so appearance acceptance failed.

<a id="cc-live-verification-current"></a>

### 7.2 Latest Live-Scene Retest (2026-12-19)

2026-12-19, baseline commit `343894c`. Environment: Maya 2024, Python 3.10.8, MtoA 5.5.6.2, Redshift 2027.1.0, V-Ray 7.40.02, lookdevKit 1.0, and OCIO `ACEScg`. Only `RedshiftMaterial` was converted; eight `RedshiftStandardMaterial` nodes were excluded. Arnold and V-Ray each ran in a separate process starting from the original scene, without saving the scene, modifying reference files, or rendering. The source scene and all reference files retained matching hashes before and after conversion.

| Check | Arnold historical | Arnold current | V-Ray historical | V-Ray current |
|---|---:|---:|---:|---:|
| Conversion succeeded | 203/203 | 203/203 | 203/203 | 203/203 |
| CC effective-multiplier verification | 49/49 | 49/49 | 49/49 | 49/49 |
| Conversion failures | 0 | 0 | 0 | 0 |
| Materials with issues | 46 | 1 | 41 | 37 |

Current conversion time (material conversion phase only): about 2.24 seconds for Arnold and 2.27 seconds for V-Ray; excludes Maya startup, scene loading, and full diagnostics, and is not a fixed performance commitment.

- Both targets completed all 203 materials and their SG wiring. The scene contained 53 source CCs; 49 participated in conversion, while the other four served only excluded materials and remained unchanged.
- The former Arnold gain mis-mapping issue and the former 37 V-Ray Brightness out-of-range issues did not recur.
- All 36 Arnold `Saturation=0.7` values mapped correctly. The `Gamma=1.5 / Level=1.25` combination mapped correctly in both Arnold and V-Ray, and the V-Ray Gamma derived parameter group read back as expected.
- Each target retained one non-neutral Contrast `not_writable` hint; V-Ray additionally retained 36 Saturation `unsupported_algorithm` hints. These current 37 V-Ray issues differ in cause from the historical 37 Brightness out-of-range issues. All remaining hints are expected degradation defined by the shipped configuration.

**CC in-place replacement.** Conversion preserved old CC nodes; target CCs took over upstream inputs and redirected downstream connections; the `layeredTexture` intermediate node stayed in place without cloning. Each target converted one actual participating `outColorR` component path correctly; the scene's other `outColorR` path belonged only to an excluded material and remained unchanged. No CC compensation or helper nodes were added. Shared CC, serial CC, and constant-input cases were verified in separate synthetic real-Maya scenes.

**Cross-stage failure propagation.** The targeted verification contained six primary cases and eight supplemental cases. Neutral Contrast allowed Gamma to be written. Non-neutral unwritable Contrast, Contrast driven by a real upstream node, read failure, missing attribute, and out-of-range Saturation all correctly prevented dependent Gamma writes. The checks recorded actual write calls rather than relying solely on target attribute defaults. Valid Gain and wiring were retained, source-parameter failures and target dependency failures were reported separately, and other materials and candidate target modes were unaffected. `read_failed` and `missing_attribute` used local fault injection; the other primary cases used real Maya nodes and properties.

This verification covered parameter mapping, actual attribute readback, node networks, SG wiring, and issue reporting. It did not perform rendering and does not establish final image or pixel equivalence. The customer scene had no displacement connections, so this does not demonstrate live-scene displacement conversion. The historical color-chart acceptance limit remains linear RGB per-channel absolute error ≤ 0.05; these results do not reinterpret or supersede the historical color-chart results in 7.3.

<a id="cc-results"></a>

### 7.3 Three-Way Color Chart Tests

The full per-patch and synthetic-board tables are maintained in [CONVERSION_SPEC_zh.md](CONVERSION_SPEC_zh.md#cc-results); this section gives a summary, while the Chinese version contains the detailed tables and explanations.

**Acceptance.** For each of 24 ACEScg ColorChecker 2014 patches, take the mean linear EXR RGB over the central area. The largest absolute channel difference against Redshift 2027.1.0 updated mode must be at most **0.05**. This threshold applies to rendered colors only. The target bypass errors were below 0.00005. Redshift neutral CC differed from bypass by up to 0.00293. No baseline subtraction was applied.

| Redshift input | Arnold maximum error | V-Ray maximum error |
|---|---|---|
| Saturation 0.7, Level 2 | 0.00580, pass | 0.18616, fail with saturation −0.3 |
| Contrast 0.1 | 0.21662, fail | 0.21662, fail |
| Gamma 1.5, Level 1.25 | 0.00316, pass | 0.00316, pass with compensated gain |

**Limits.** On 23 nonnegative SDR and five HDR samples, Arnold desaturation at 0.7 and both gamma combinations above stayed below 0.001. Two negative samples exposed different sign handling. Arnold clips HSV saturation at 1, with errors up to 0.30 for saturation 1.5 on SDR samples. V-Ray uses the midpoint of the largest and smallest RGB components for desaturation. Neither target reproduced the nonlinear source contrast with a linear slope. See the [full numeric results](CONVERSION_SPEC_zh.md#cc-results) and [test instructions](../tests/README.md).

After changing mappings, run the [automated tests](../tests/README.md); when the local archive is available, recheck brightness with the reference render script `opencode/cc_lab/p7_reference_render.py`. Configuration fields and node-addition steps are in [CC node configuration](CONFIG_GUIDE.md#cc-node-config).
