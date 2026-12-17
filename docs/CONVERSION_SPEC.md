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

### 1.3 Value Transfer Rules

- **V-Ray emission** uses `illumColor = emissionColor × emissionWeight`. A constant zero weight produces black even with a texture. A weight of one preserves the color input. Other static values are multiplied directly. A driven weight or a texture with a fractional weight uses a target-side `multiplyDivide`. Converting back preserves effective emission, but the original separate factors and any muted texture cannot be recovered from the color alone.
- **V-Ray SSS** transfers color and weight. The `VRayMtl` mapping omits `subsurfaceRadius` and `subsurfaceScale`, so conversions from V-Ray use the target defaults. Conversion logs this limitation even when scattering is off. An active or driven SSS weight or a connected unmapped radius or scale is reported as an issue on the result. The converter does not create a separate FastSSS material.
- **Texture connections**: Migrated via `_smart_connect()` — tries direct connection first, falls back to `outColor` then `outAlpha` for type incompatibility
- **Alpha Is Luminance** runs only after successful conversion, including any required SG rewiring. It scans target material connections using the **actual attribute names** from the target config and **recursively traces upstream** (through intermediate nodes like CC/ramp/layeredTexture/bump); if an `outAlpha` output is found in the chain, automatically enables `alphaIsLuminance` on the source texture node (skipped for Redshift; `opacity` channel is exempt to avoid enabling luminance on genuine alpha maps).
  - Each newly enabled node logs `INFO`. Nodes already enabled log `DEBUG`. Neither adds an issue. A failed write logs `WARN` and adds a non-critical issue. The material conversion still succeeds.
  - Changing a shared `file` node can affect other materials using its `outAlpha`.
  - In Maya 2024 tests, a locked attribute or an incoming connection prevented enabling an attribute set to false. The converter leaves locks and connections intact. An enabled attribute needs no write. Locking only the node still allowed writes to its unlocked attribute.
- **Numeric values**: Copied directly (float/int); **non-finite** values (NaN / Inf) are refused and recorded as an `issue` (Maya accepts NaN silently, producing render artefacts); if the target attribute is `float3`/`double3` (e.g., Arnold `opacity`/`subsurfaceRadius`, V-Ray `opacityMap`, Redshift `ms_radius`), the value is broadcast to all three channels `(v, v, v)`
- **Color values**: Copied directly (tuple/list, length >= 3); if target attribute is float, falls back to first channel value
- **Source inversion**: If the source config declares a common attribute under `material.invert`, it is inverted as `1 - x` — scalars in place; texture/CC connections get a Maya `reverse` node inserted on the edge into the target plug (source network untouched)
- **Failure classification**: **Critical** channel failures (prerequisites / CC chains / bump-normal / displacement) fail the whole material and abort the conversion (`reason` + `converted=False`); **non-critical** failures (single attribute / emission / alphaIsLuminance / reverse) go into `ConversionResult.issues` (`converted` stays True, summarized as `with_issues`)
- **Anisotropy sign is not mappable**: `specularAnisotropy` is unsigned `[0, 1]` on Arnold / RedshiftOpenPBR, while V-Ray / RedshiftMaterial allow `[-1, 1]` (negative stretches along the x/u axis). When the source is negative and the target unsigned the value cannot be mapped: it is handled as a non-critical failure (recorded in `issues`, `converted` stays True) and the direction is lost; `rotation` is not converted either
- **Connection chains**: On cross-renderer conversion, upstream CC nodes are replaced in place at any chain depth (direct, through intermediate nodes, or serial CC chains); intermediate nodes stay in place and no clones or CC compensation nodes are created. The replacement takes the connected input or constant RGB (readback verified) and redirects all downstream signal plugs—including the source material, unselected materials sharing the CC, intermediate nodes, and exact outputs such as `outAlpha`/components—then disconnects the replaced old links and keeps the old CC node. Same-renderer conversion reuses the existing CC chain unchanged. **Save the scene first:** in-place replacement changes the original network and can affect unselected shared consumers; a failed material rolls back its CC rewiring and reports rollback failures while earlier successful materials stay (see 3.6)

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

New bump/normal node naming: `{source_node_name}_{renderer_short}{Bump|Nrm}`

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

### 3.1 Conversion Flow

```
mode/switch read → raw value/driver/read state → common parameters → algorithm/capability matching → target mode/encoding → ordered write + readback → wiring and issue summary
```

- The source node matches exactly one configured mode by `node_type` and mode switches. Missing switches, no match, ambiguity, read failure or a driven switch reports an unknown mode without guessing a default.
- Common parameters are `gain` (RGB multiplier, duplicate mappings multiply per channel), `offset` (RGB additive offset, duplicate mappings add), `gamma` (> 0), `contrast` and `contrast_pivot` (evaluated together only when contrast is non-neutral), `saturation`, and `hue` (signed angle, 360-degree period). Neutral values are omitted and logged at DEBUG.
- Read/write failures, missing or driven parameters, bad shapes/non-finite values, out-of-range/unrepresentable values and unconfirmed operations marked `writable: false` are reported per item while other parameters and usable wiring continue. `accepts` guards limit supported values and cross-parameter combinations (for example Redshift updated S in [0,1], Gamma in {1.5,2} with Level in {1,1.25,2}); out-of-scope values and unverified combinations report `out_of_scope`/`unsupported_combination` and keep representable parameters. Known negative parameters (Level<0, S<0, gamma<=0) are reported; images are not scanned and unknown texture pixels are assumed nonnegative.
- Target modes are selected in `target_modes` order: full coverage of all non-neutral parameters first, otherwise the mode representing the most parameters, with ties keeping the earlier mode. Algorithm families must match and must not be `unknown`; linear contrast requires pivot equality with a target `fixed_pivot` or a writable target `contrast_pivot`. This version writes no approximate rules, inserts no helper/compensation nodes and performs no combination reordering; `derived` outputs (`constant`/`power`) on the same native target CC are encoded with their owner mapping and gain remains represented once; `target_only` mappings are target-write-only and skipped on the source side (so target-only mappings such as V-Ray Advanced Contrast are never misread as source Gamma).
- Write sequence: create the target node → apply target mode switches in `when` order and verify readback (failure is critical and blocks the SG commit) → write representable non-neutral parameters and their `derived` outputs in `params` order (when one generic parameter has multiple mappings, write the other paths to their raw neutral value first, then the selected encoding; attributes emitted by another mapping's `derived` outputs are not written twice) → read back with float32 tolerance and range checks (ordinary failures become WARN `issues` and do not abandon usable wiring) → stage and verify the target CC input (connected input or constant RGB) → redirect all downstream signal plugs of the replaced source CC(s) to their replacements and disconnect the old replaced links (including old CC input), retaining intermediate and old CC nodes → wire the target material channel. A failed material rolls back its CC edge changes; rollback failures are reported.
- CC input transfer: a connected source CC input feeds the target CC configured input; an unconnected source CC input copies its constant RGB value to the target CC configured input and verifies readback. Connection queries are incoming-only and distinguish a failed query from an unconnected input. Input query, constant read, target write and readback/verification failures are critical, reported, and block the SG commit; a failed target CC is never cached for reuse.
- Issues are deduplicated per material by `(source CC node, target renderer, parameter or switch, reason code)`; `begin_material()` clears per-material issue state while keeping the batch reuse cache, and `reset()`/`end_batch()` clears reuse and issue caches. A shared source CC is converted once per batch and its replacement reused across materials. Messages include node, parameter/switch, raw value, attempted value and reason; logs are never parsed back for results.

### 3.2 Renderer Configurations and Writable Scope

| Renderer | CC Node Type | Input Attribute | Output Attribute | Writable scope |
|---|---|---|---|---|
| **Maya** | `colorCorrect` | `inColor` | `outColor` | all mappings detection/report only (`writable: false`) |
| **Arnold** | `aiColorCorrect` | `input` | `outColor` | all confirmed mappings writable; Gamma is limited by `accepts` to measured values/combinations and Saturation to [0,1] (desaturation); hue period 1 turn, no hard range |
| **Redshift** | `RedshiftColorCorrection` | `input` | `outColor` | `level` (gain, nonnegative multiplier) writable; `default` mode gamma/contrast/saturation/hue detection/report only; `updated` additionally supports `saturation` (S in [0,1] to Arnold) and `gamma` (measured g in {1.5,2}, L in {1,1.25,2}), contrast/hue remain report-only |
| **V-Ray** | `VRayColorCorrection` | `texture_map` | `outColor` | `standard` all writable; `advanced_gain` writes `gain`/`offset` plus the guarded Gamma combination (`adv_contrast=g`, `adv_base=1`, `adv_brightness=L**g`), contrast remains approximate report-only and unrelated power contrast is not enabled; saturation/hue unconfirmed report-only (V-Ray Advanced saturation treats native 0 as neutral and nonzero including +1 as report-only); `advanced_fstops` source decode only; Printer Lights mode unsupported |


Redshift targets use the default mode, which writes Level only. For updated sources, Level 2 and saturation 0.7 produce Arnold multiply 2 and saturation 0.7. V-Ray retains gain 2 and reports saturation. Gamma 1.5 and Level 1.25 produce Arnold gamma 1.5 and multiply 1.25, or V-Ray Advanced Contrast 1.5, Base 1 and Gain `1.25 ** 1.5`.

Undeclared attributes are not reported. A locked, undriven Base with verified correct value can retain the warning and continue. A failed linked write triggers recovery to plain gain. If recovery cannot be verified, the SG commit is blocked. See [adding a CC node](CONFIG_GUIDE.md#cc-setup).

### 3.3 Hue Period, Center and Range

Common Hue is a **signed angle** with a fixed 360-degree period; `common.json` has no hue period field. Raw units per full turn (`period`), neutral raw value (`center`) and hard bounds (`range`, endpoints may be null) are declared on each Hue mapping in config:

Color-correction mappings derive their native Maya attribute type and common parameter type from `encoding` through one shared lookup (for example `broadcast_float` is a scalar native attribute representing RGB `gain`). Parameter and `derived` mappings omit `type`, which validation rejects as an unknown field; `common.json` parameter entries keep `type`, `neutral` and `combine`. Unknown encodings and removed fields are rejected before any color-correction config is loaded.

| Renderer | Attribute | `period` (raw units/turn) | `center` (neutral raw) | Hard range |
|---|---|---|---|---|
| **Maya** | `colorCorrect.hueShift` | 360 | 0 | `[0, +∞)` (soft max 360 is not a hard bound) |
| **Arnold** | `aiColorCorrect.hueShift` | 1 | 0 | none (soft `[-1, 1]` does not restrict writes) |
| **Redshift** | `RedshiftColorCorrection.hue` | 360 | 0 | `[0, 360]` |
| **V-Ray** | `hue_shift` | 360 | 0 | `[-180, 180]` |

Decode: `degrees = (raw - center) × 360 / period`. Encode: `raw = center + degrees × period / 360`, then add/subtract integer target periods and choose the representative inside the target hard range nearest neutral (`center`). Without a hard range keep the converted value; if no representative fits, report unrepresentable and do not write.

Unit conversion only. Redshift Hue is currently detection-only. Redshift `hue=90` → Arnold `hueShift=0.25`, V-Ray `hue_shift=90`; Redshift `hue=270` → Arnold `hueShift=0.75`, V-Ray `hue_shift=-90` (nearest-to-neutral representative).

### 3.4 CC Upstream Detection

Two detection strategies:

1. **Direct connection**: detected immediately when the material attribute is directly connected to a CC node
2. **Upstream search** (`listHistory()` and upstream connection traversal): scans the full upstream history at any depth, including intermediate nodes (layeredTexture, ramp, multiplyDivide, etc.) and serial CC chains. All detected CC nodes are converted in place (see 3.6)

### 3.5 Multi-Channel Deduplication

If the same source CC node drives multiple material channels (directly or through intermediate nodes, e.g. baseColor + subsurfaceColor), the converter creates only **one** target CC node and reuses it for every channel and downstream consumer. A source CC shared by multiple materials in one batch is converted once and its replacement reused for the rest of the batch.

### 3.6 In-Place Replacement and Shared Connections

On cross-renderer conversion, every upstream CC node is replaced in place, regardless of chain depth or shared use. Intermediate nodes (layeredTexture, ramp, multiplyDivide, etc.) and the old CC nodes stay in the scene; no intermediate or CC clones and no CC compensation/helper nodes are created.

For each replaced CC:

1. Preserve parameter behavior (mode selection, encoding, ordered writes/readback, WARN issues) and transfer its input: connect the source upstream input, or copy the constant RGB input and verify readback.
2. Redirect all downstream signal plugs from the old CC to the replacement with the same output plug where possible (including source material, unselected materials sharing the CC, intermediate nodes, downstream branches, and exact outputs such as `outAlpha`/components).
3. Disconnect the replaced old links, including the old CC input, and keep the old CC node.

Serial CC chains are replaced link by link in the same order; intermediate nodes remain in place. Same-renderer conversion reuses the existing CC chain unchanged.

> **Warning — save the scene first.** In-place replacement changes the original network and affects unselected materials that share a CC. Batch conversion runs in one Maya Undo chunk; if a material fails after rewriting CC edges, that material's CC rewiring is rolled back and rollback failures are reported (`ConversionResult.rollback_failures` and `reason`), while earlier successful materials stay converted.

### 3.7 Node Naming

New CC node naming: `{source_CC_name}_{renderer_short}`

- `cc_test_color` → Redshift → `cc_test_color_rs`
- `CC_sofa_sss` → Arnold → `CC_sofa_sss_ai`

### 3.8 No CC Support in Target Renderer

If the target renderer has no CC node configuration, CC conversion is skipped: the raw input of a direct CC connects directly to the target material attribute. An indirect chain has no configured replacement to redirect to, so it is reported unsupported and left unwired with the source network untouched.

### 3.9 Scene and color tests

**Historical live-scene verification (before the new mappings).** Two independent conversions of 203 RedshiftMaterial nodes to Arnold and V-Ray each produced 203 correct SG connections and 49 correct CC gains out of 53 source CCs. Eight RedshiftStandardMaterial nodes were excluded. All 37 former V-Ray brightness overflows were resolved. The original file and ten references retained their hashes. The 46 Arnold and 41 V-Ray materials with issues included 36 saturation, one contrast and one gamma case per target. Alpha Is Luminance changed in memory on nine shared file nodes across eight materials for Arnold and three across three materials for V-Ray. Four gain references passed per target. The full-scene previews showed magenta in Arnold and near-black output in V-Ray, so appearance remains unverified.

**Acceptance.** For each of 24 ACEScg ColorChecker 2014 patches, take the mean linear EXR RGB over the central area. The largest absolute channel difference against Redshift 2027.1.0 updated mode must be at most **0.05**. This threshold applies to rendered colors only. The target bypass errors were below 0.00005. Redshift neutral CC differed from bypass by up to 0.00293. No baseline subtraction was applied.

| Redshift input | Arnold maximum error | V-Ray maximum error |
|---|---|---|
| Saturation 0.7, Level 2 | 0.00580, pass | 0.18616, fail with saturation −0.3 |
| Contrast 0.1 | 0.21662, fail | 0.21662, fail |
| Gamma 1.5, Level 1.25 | 0.00316, pass | 0.00316, pass with compensated gain |

**Limits.** On 23 nonnegative SDR and five HDR samples, Arnold desaturation at 0.7 and both gamma combinations above stayed below 0.001. Two negative samples exposed different sign handling. Arnold clips HSV saturation at 1, with errors up to 0.30 for saturation 1.5 on SDR samples. V-Ray uses the midpoint of the largest and smallest RGB components for desaturation. Neither target reproduced the nonlinear source contrast with a linear slope. See the [full numeric results](CONVERSION_SPEC_zh.md#cc-results) and [test instructions](../tests/README.md).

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

New displacement node naming: `{source_material_name}_{renderer_short}Disp`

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

## 5. Node Creation & Hypershade Registration

All node types are created using `cmds.shadingNode()` to ensure automatic Hypershade registration:

| Node Type | shadingNode Mode |
|---|---|
| Material | `asShader=True` |
| Bump/Normal | `asUtility=True` |
| Color Correction | `asUtility=True` |
| Displacement | `asUtility=True` |

---

## 6. Old Node Handling

Converted **materials**, **bump/normal nodes**, **color correction nodes**, and **displacement nodes** are **preserved in the scene** and disconnected from shadingEngine — **not deleted**, for manual comparison or rollback.

---

## 7. Texture Connection Compatibility

All texture connections are handled via `_smart_connect()`, trying three connection methods in order:

1. **Direct**: `cmds.connectAttr(src_plug, dst_plug, force=True)`
2. **outColor**: `src_node.outColor → dst_plug` (resolves float → color type incompatibility)
3. **outAlpha**: `src_node.outAlpha → dst_plug` (resolves alpha → float type incompatibility)

---

## 8. Batch Conversion

UI supports batch conversion of multiple materials:

1. Select materials in Hypershade or objects in viewport
2. Tool auto-detects each material's renderer type
3. Materials already in target type are automatically skipped
4. Remaining materials are converted sequentially
5. Newly created materials are automatically selected after conversion

**Result semantics** (see `material_convert/core/conversion/results.py`): each material produces a
`ConversionResult` (`created` / `converted` / `wired` / `total_sgs` /
`skipped` / `reason` / `sg_failures` / `restored` / `wired_before_rollback` /
`rollback_failures`). A conversion whose shading-engine reconnection failed
for **every** SG is reported as failed (not a silent success), because the
scene would still render the old material. When the SG wiring **snapshot is
incomplete** (any slot failed to read) the conversion aborts **before** rewiring:
`reason` becomes `failed to snapshot shading engine wiring`, the unreadable slots
are listed in `sg_failures`, and the original SG wiring and texture luminance settings stay intact. The new material remains in the scene (the result counts as
`unwired`: created but never wired). Because the commit is transactional (any
failure rolls back), `wired` is only `0` or `total_sgs`; `partial_wired` is a
reserved capability and currently unreachable, while the pre-rollback count is
reported through `wired_before_rollback`. Conversion run by `convert_all(...,
on_progress=...)` reports per-material progress to the UI, which repaints the
progress bar during the batch instead of after it completes. Each material's CC
edge rewiring is also transactional: if the material fails or the SG commit
fails, that material's redirected edges and old CC inputs are restored and
rollback failures are reported in `rollback_failures` and `reason`; earlier
successful materials in the same batch keep their conversions. Batch conversion
wraps all materials in one Undo chunk.

---
