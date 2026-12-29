# Compatibility and Known Limitations

**English** · [简体中文](COMPATIBILITY_zh.md) · [Home](../../README.md)

This guide describes compatibility and known limitations for all renderers, material types, node chains, and texture behaviors supported by materialConvert's current configuration. It corresponds to version identifier `v1.1.1`. The content is derived from the actual files in `config/`, the conversion and building code, and the existing validation records; those records prove only the conditions, assets, and combinations they explicitly list, not appearance or pixel equivalence for untested combinations. No render was newly executed for this guide.

## 1. Scope and Legend

### 1.1 Legend

| Marker | Meaning |
|---|---|
| **Supported** | A mapping or explicit flow exists in configuration; values or connections are transferred or built directly under the conditions listed in that section. |
| **Conditional** | Reads or writes only when the listed mode, prerequisite, range, value scope, or dependency combination is satisfied; otherwise the reason is reported and whether submission is blocked is stated in that section. |
| **Approximate** | Expressed through formulas, statistics, or conversions; not an exact reconstruction of the original parameter. Logs a WARN `issue`; visual review is required. |
| **Detection/report only** | The mapping is `writable: false` or uses algorithm `unknown`; non-neutral source values are reported but never enter the common parameters, and targets never write them. |
| **Unmapped/omitted** | The target has no mapping for that common attribute. Non-neutral, non-black, or connected source values log a WARN `issue` as described in that section; material submission is not blocked. |
| **Critical failure/rejection** | Logs ERROR; the material has `converted=False`, the material's touched CC edges are rolled back under the transaction, and no new SG wiring is committed. |
| **Unverified** | Render or end-to-end evidence is missing; even when configuration or unit tests allow it, no appearance, arbitrary combination, or untested input result is promised. |

An `issue` (warning) differs from `critical` (critical failure): unless a section explicitly marks otherwise, parameter read failures, non-writable values, algorithm mismatches, omitted target mappings, metalness approximations and rejected reverse inferences, and foreign node-pattern warnings are only recorded in `issues`. The material remains `converted=True` and counts under `with_issues`. Critical failures occur in attribute prerequisites, the CC chain, bump/normal, displacement, or SG commit, and block that material's submission and trigger the corresponding rollback.

## 2. Supported Versions and Environments

### 2.1 Runtime Requirements

- **Tool version:** `VERSION` is `v1.1.1`; the main window title shows `Material Builder & Converter v1.1.1`.
- **Maya:** Maya 2024 and later on Windows, using the PySide bundled with Maya. The tool has zero external runtime dependencies and uses only `maya.cmds`.
- **RenderMan:** `PxrSurface` conversion and building target only **RenderMan for Maya 28.0 on Maya 2027** (plug-in `RenderMan_for_Maya`); `PxrColorCorrect`, `PxrBump`, `PxrNormalMap`, and `PxrDisplace` use the same environment. Other RenderMan materials (for example Radiance or PxrLayer materials) are not configured, and other RenderMan versions are unverified.
- **Renderer plug-ins:** Converting or building into a renderer requires its plug-in to be installed and loadable, because it creates the target material and node types. Config Validation marks an entire group SKIP when its plug-in is unavailable instead of falsely reporting spelling errors.
- **Validation environment:** CC live validation and fair comparisons used Maya 2024, Python 3.10.8, MtoA 5.5.6.2, Redshift 2027.1.0, V-Ray 7.40.02, lookdevKit 1.0, with OCIO `ACEScg`; the KitBash3D Storefronts report used Maya 2024, MtoA 5.5.6.2, Redshift 2026, and V-Ray 7. RenderMan experiments and formal converter acceptance used Maya 2027 and RenderMan for Maya 28.0. The offline test suite runs on Ubuntu, Python 3.11, and PySide6; Maya integration tests run locally through `mayapy` and are not part of CI. Those are development/CI environments, not user runtime requirements.
- **Config validation:** The Log tab's Config Validation creates temporary Maya nodes to verify `node_type`, attribute spelling/types/enums/limits, and registry cross-references. A config directory with errors is rejected as a whole (the CC directory atomically), with no partial publication. `plugin` in JSON belongs only to the corresponding material or CC node.

### 2.2 Renderer Registry

| Renderer | Registry ID | Node short name | Plug-in | SG surface/displacement slots | `alpha_is_luminance` | Default CC node | Configured materials |
|---|---|---|---|---|---|---|---|
| Arnold | `arnold` | `ai` | `mtoa` | `surfaceShader` / `displacementShader` (default) | `true` (default) | `aiColorCorrect` | `aiOpenPBRSurface`, `aiStandardSurface` |
| Maya | `maya` | omitted, falls back to `maya` | — (native; `colorCorrect` uses `lookdevKit`) | default | `true` (default; no material target) | `colorCorrect` | — (`native` group; cannot be `material.renderer`) |
| Redshift | `redshift` | `rs` | `redshift4maya` | default | `false` | `RedshiftColorCorrection` | `RedshiftMaterial`, `RedshiftOpenPBRMaterial`, `RedshiftStandardMaterial` |
| RenderMan | `renderman` | `rm` | `RenderMan_for_Maya` | `rman__surface` / `rman__displacement` | `false` | `PxrColorCorrect` | `PxrSurface` |
| V-Ray | `vray` | `vray` | `vrayformaya` | default | `true` (default) | `VRayColorCorrection` | `VRayMtl` |

Additional rules:

- **Dedicated SG slots:** Renderers declare `surface_slot` / `displacement_slot` in `config/renderers.json`; currently only RenderMan declares dedicated slots. Converter and Material Builder use them when the SG has the attribute and otherwise fall back to the standard Maya slots (Builder logs WARN, converter logs DEBUG).
- **Foreign RenderMan native node patterns:** `native_patterns` lists `PxrTexture`, `PxrRemap`, `PxrDispTransform`, `PxrMetallicWorkflow`, `PxrMix`, `PxrArithmetic`, `PxrLayer`, and `PxrLayerMixer`. When exporting a RenderMan material cross-renderer to another target, these types found in upstream history log a WARN issue (displacement skips and reports); the converter neither evaluates nor rewrites them. A failed history query logs `Unverified upstream pattern`.
- **Alpha Is Luminance policy:** Defaults to `true`; Redshift and RenderMan explicitly set `false`. See 4.6.
- **Registry-level boundaries:** A missing or corrupt `config/renderers.json` rejects the dependent material, CC, and bumpNormal configuration as a whole without falling back to a built-in list; materials, CC, or bumpNormal sections naming an unregistered renderer are not published. The `native` group has no material configuration and provides only the native `colorCorrect` CC, `bump2d` bump/normal, and standard light-color conventions.

### 2.3 Material Types

| Material type | UI name | Renderer | Plug-in | Conversion suffix | Builder support | Notes |
|---|---|---|---|---|---|---|
| `aiOpenPBRSurface` | Arnold OpenPBR Surface | Arnold | `mtoa` | `_aiPBR` | Yes | All 27 common attributes have direct mappings |
| `aiStandardSurface` | Arnold Standard Surface | Arnold | `mtoa` | `_aiStd` | Yes | All 27 common attributes have direct mappings |
| `PxrSurface` | RenderMan PxrSurface | RenderMan | `RenderMan_for_Maya` | `_pxrSurf` | Yes | Maya 2027 / RfM 28.0 only; no direct metallic; no `specularWeight` / `specularColor` / `coatWeight` / `coatColor` / `coatIor` / `subsurfaceRadius` / `subsurfaceScale` / `fuzzRoughness` |
| `RedshiftMaterial` | Redshift Material | Redshift | `redshift4maya` | `_rsStd` | Yes | Material-level and metallic prerequisites in 4.5 |
| `RedshiftOpenPBRMaterial` | Redshift OpenPBR | Redshift | `redshift4maya` | `_rsPBR` | Yes | All 27 common attributes have direct mappings |
| `RedshiftStandardMaterial` | Redshift Standard Material | Redshift | `redshift4maya` | `_rsStdMat` | Yes | All 27 common attributes have direct mappings |
| `VRayMtl` | V-Ray | V-Ray | `vrayformaya` | `_vray` | Yes | Emission color/weight folding; missing `subsurfaceRadius` / `subsurfaceScale` / `emissionWeight` |

Every configured material outputs through `outColor` (`PxrSurface` declares it explicitly; the others use the default). New or unknown material types are outside this guide; adding a configuration can make a material appear in target lists automatically, but Builder supports only implemented channel strategies.

## 3. Conversion Directions and Bidirectional Support

All 7 material types are configured as both sources and targets in any cross-type direction: 42 directed directions (7 × 6). Same-type materials are skipped without creating a new material. In the matrix below rows are sources and columns targets; `Yes` means the configuration supports creating that target material, and `Skip` means same-type skip.

| Source \ Target | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `aiOpenPBRSurface` | Skip | Yes | Yes | Yes | Yes | Yes | Yes |
| `aiStandardSurface` | Yes | Skip | Yes | Yes | Yes | Yes | Yes |
| `PxrSurface` | Yes | Yes | Skip | Yes | Yes | Yes | Yes |
| `RedshiftMaterial` | Yes | Yes | Yes | Skip | Yes | Yes | Yes |
| `RedshiftOpenPBRMaterial` | Yes | Yes | Yes | Yes | Skip | Yes | Yes |
| `RedshiftStandardMaterial` | Yes | Yes | Yes | Yes | Yes | Skip | Yes |
| `VRayMtl` | Yes | Yes | Yes | Yes | Yes | Yes | Skip |

Conditions and boundaries of bidirectional support:

- **Not full attribute equivalence:** The matrix only states that the direction works and the target material can be created. Exact per-channel mappings, approximations, unmapped omissions, and critical rejections are in sections 4 to 9. A channel without a target mapping records a WARN `issue`; it does not fail the material.
- **Prerequisites:** Target plug-ins must be able to create the nodes; material/channel prerequisite failures (for example failing to set V-Ray `useRoughness=1`) are critical and abort the material. Critical CC-chain failures, unrelated target-slot connections, incomplete SG snapshots, and similar conditions also block submission, as detailed in section 11.
- **RenderMan validation boundary:** In configuration, `PxrSurface` converts bidirectionally with all other 6 materials, but current formal converter acceptance and renders cover only the two Arnold materials ↔ `PxrSurface`. The other directions are covered by configuration/unit tests only, without batch live-scene or render acceptance. See section 12.
- **Same-renderer conversion:** Same-type materials are skipped; when a same-renderer upstream CC chain exists, it is reused unchanged. Only cross-renderer conversion replaces CC in place.
- **Old nodes retained:** Conversion creates the target material and required new nodes but never deletes the source material, old bump/normal, old CC, intermediate nodes, or old displacement node. It only disconnects the converted links and completes SG rewiring.

## 4. Material Attribute Mappings and Value Rules

Each table lists direct mappings from common attributes to native Maya attributes per material; `—` means the material has no mapping for that common attribute. All value transfer follows the common rules in 4.5 and the metalness path in section 5.

### 4.1 Base and Specular Channels

| Common attribute | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `baseColor` | `baseColor` | `baseColor` | `diffuseColor` | `diffuse_color` | `base_color` | `base_color` | `color` |
| `baseColorWeight` | `baseWeight` | `base` | `diffuseGain` | `diffuse_weight` | `base_weight` | `base_color_weight` | `diffuseColorAmount` |
| `metallic` | `baseMetalness` | `metalness` | — (joint approximation) | `refl_metalness` | `base_metalness` | `metalness` | `metalness` |
| `roughness` | `baseDiffuseRoughness` | `diffuseRoughness` | `diffuseRoughness` | `diffuse_roughness` | `base_diffuse_roughness` | `diffuse_roughness` | `roughnessAmount` |
| `specularWeight` | `specularWeight` | `specular` | — | `refl_weight` | `specular_weight` | `refl_weight` | `reflectionColorAmount` |
| `specularColor` | `specularColor` | `specularColor` | — | `refl_color` | `specular_color` | `refl_color` | `reflectionColor` |
| `specularRoughness` | `specularRoughness` | `specularRoughness` | `specularRoughness` | `refl_roughness` | `specular_roughness` | `refl_roughness` | `reflectionGlossiness` * |
| `specularAnisotropy` | `specularRoughnessAnisotropy` | `specularAnisotropy` | `specularAnisotropy` | `refl_aniso` | `specular_roughness_anisotropy` | `refl_aniso` | `anisotropy` |
| `ior` | `specularIOR` | `specularIOR` | `specularIor` | `refl_ior` | `specular_ior` | `refl_ior` | `refractionIOR` |

### 4.2 Transmission and Geometry Channels

| Common attribute | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `transmissionWeight` | `transmissionWeight` | `transmission` | `refractionGain` | `refr_weight` | `transmission_weight` | `refr_weight` | `refractionColorAmount` |
| `transmissionColor` | `transmissionColor` | `transmissionColor` | `refractionColor` | `refr_color` | `transmission_color` | `refr_color` | `refractionColor` |
| `opacity` | `geometryOpacity` | `opacity` | `presence` | `opacity_color` | `geometry_opacity` | `opacity_color` | `opacityMap` |
| `thinWalled` | `geometryThinWalled` | `thinWalled` | `thinGlass` | `refr_thin_walled` | `geometry_thin_walled` | `refr_thin_walled` | `refrThinWalled` |

### 4.3 Subsurface, Coat, and Fuzz Channels

| Common attribute | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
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

### 4.4 Emission and Displacement Channels

| Common attribute | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| `emissionWeight` | `emissionLuminance` | `emission` | `glowGain` | `emission_weight` | `emission_luminance` | `emission_weight` | — (folded) |
| `emissionColor` | `emissionColor` | `emissionColor` | `glowColor` | `emission_color` | `emission_color` | `emission_color` | `illumColor` |
| `displacementScale` | `scale` | `scale` | `dispAmount` | `scale` | `scale` | `scale` | `scale` |
| `displacementTexture` | `displacement` | `displacement` | `dispScalar` | `texMap` | `texMap` | `texMap` | `displacement` |

**Emission divisor and multiplier.** `material.emission_scale` defines the native divisor `D` required for one unit of linear emitted intensity: independent-weight materials give `E = C × W / D`, folded materials give `E = C / D`, and the conversion multiplier `f = D_target / D_source` is applied once, including different materials on the same renderer. Current declarations: `aiOpenPBRSurface` reads `defaultArnoldRenderOptions.nitsPerUnit` (`aiOptions`, validated default `1000` when the node is missing); `RedshiftOpenPBRMaterial` selects `683` when `redshiftOptions.enableUnits` (`RedshiftOptions`) is on and `1000` when off (default `683` when missing); other materials use fixed `1`, and `VRayMtl` keeps folded weight. Conversion reads actual scene nodes or uses the validated default with logged origin; an existing node that fails to read, misses the attribute, or has an invalid value skips that material's emission writes with WARN and `issues` instead of passing wrong values through, without initializing settings nodes or changing scene units. A batch shares one settings snapshot, standalone conversions reread, and cleanup happens at completion or exception. Typical chain: `aiStandardSurface` weight 5 (Arnold default) → `aiOpenPBRSurface` `5000` → `RedshiftOpenPBRMaterial` `3415` with units on / `5000` with units off → `aiStandardSurface` `5`; high weights are not clamped to 1.

`*` VRayMtl's `reflectionGlossiness`, `coatGlossiness`, and `sheenGlossiness` store glossiness (inverse of roughness via `1 - x`). As a source, `useRoughness` decides: with `useRoughness=0` the values are inverted; with `useRoughness=1` those attributes already store roughness and are not inverted. `roughnessAmount` is true roughness and is never inverted. Target VRayMtl forces `useRoughness=1`.

### 4.5 Weights, Prerequisites, Inversion, and Limitations

**Color-weight pairs.** `config/material/common.json` declares 7 pairs: `baseColor/baseColorWeight`, `specularColor/specularWeight`, `transmissionColor/transmissionWeight`, `subsurfaceColor/subsurfaceWeight`, `coatColor/coatWeight`, `fuzzColor/fuzzWeight`, and `emissionColor/emissionWeight`.

- When the source color is pure black `(0,0,0)`, unconnected, and the paired static weight is `> 0`, the source-side weight is treated as `0` before attribute transfer; connected colors or connected weights are not changed.
- Beyond target materials and replacement nodes (Normal/Bump, Displacement, CC, etc.), Converter only allows `reverse` for connected glossiness-to-roughness conversion. Emission, weight folding and other compensation cannot add nodes or edit shared inputs. Compute constants directly, preserve usable connections and report losses via WARN and `issues` per material. Keep old nodes and leave Builder construction unchanged.
- **Independent weight ↔ folded weight.** Currently only VRayMtl declares `fold_weight: ["emissionColor"]`, and no `multiplyDivide` or other helper node is created:
  - Independent color + weight → folded color: computes `illumColor = emissionColor × emissionWeight × f`. Static values multiply directly; zero weight outputs black even with a texture; a connected color with effective weight (`W × f`) equal to 1 preserves its connection and transfers exactly (including CC); other constant or connected cases retain the usable color (write static color unchanged or pass the connected color) and log per-material warnings for unfolded weight, unapplied multiplier, or lost dynamic driver. Original independent factors or disabled textures cannot be recovered.
  - Folded color → independent color + weight: transfers the color; static pure black sets target weight 0, while other constants or connected color set weight `f`. Original weight, original color, or disabled texture cannot be recovered.
  - Independent ↔ independent: preserve color; write static weight as `W × f` (no clamp), keep dynamic weight connections and warn about the unapplied multiplier when `f ≠ 1`. Folded ↔ folded: write static `C × f`, keep dynamic color connections, and warn about the unapplied multiplier when `f ≠ 1`.
  - Same representation on both sides or no folding uses ordinary transfer while still applying `f` once.
- **Material-level prerequisites and inversion:**

| Material type | Target prerequisites | Source inversion | Folding / limitations |
|---|---|---|---|
| `aiOpenPBRSurface` | None | None | No missing mappings; `emission_scale` reads Arnold `nitsPerUnit` (default 1000) |
| `aiStandardSurface` | None | None | No missing mappings |
| `PxrSurface` | Joint metalness model writes `specularFresnelMode=0`, `specularModelType=1`, `specularEnergyCompensation=1`, and constant white edge color; see section 5 | None | `metallic` uses joint approximation; missing `specularWeight` / `specularColor` / `coatWeight` / `coatColor` / `coatIor` / `subsurfaceRadius` / `subsurfaceScale` / `fuzzRoughness`; limitation messages below |
| `RedshiftMaterial` | `refl_brdf=1`, `coat_brdf=1`; metallic channel sets `refl_fresnel_mode=2` | None | No missing mappings |
| `RedshiftOpenPBRMaterial` | None | None | No missing mappings; `emission_scale` selects 683/1000 via `enableUnits` (default 683) |
| `RedshiftStandardMaterial` | None | None | No missing mappings |
| `VRayMtl` | `useRoughness=1`, `reflectionColor=(1,1,1)`; SSS weight or Builder SSS channel sets `translucencyMode=6` | Inverts `specularRoughness` / `coatRoughness` / `fuzzRoughness` when `useRoughness=0` | `fold_weight: emissionColor` (no `multiplyDivide`; dynamic weight or non-scalable connections retain color and warn); missing `emissionWeight`, `subsurfaceRadius`, `subsurfaceScale`; does not touch `sssOn` and does not create a FastSSS material |

- **Limitation messages (`limitations`).** Reported only when mappings differ between both ends; when inactive, one notice per batch; when active/driven/losing values, a per-material WARN. V-Ray `subsurface` for `subsurfaceRadius`/`subsurfaceScale`: `Limited SSS support. Review scattering settings.`; PxrSurface `subsurface` for `subsurfaceRadius`/`subsurfaceScale`: `Review mean free path and scene units.`, and `fuzz` for `fuzzRoughness`: `Cone angle and roughness are not interchangeable.` Those missing parameters never transfer; the target uses material defaults or keeps its existing defaults.
- **Unmapped source values.** When the target lacks a mapping not covered by the limitations above, non-zero scalars, non-black colors, or connected source values log `no target mapping; source value omitted` (WARN `issues`); declared limitations use their own notice and are not double-reported as ordinary missing mappings. Under the PxrSurface joint path, source values that are neutral in the relevant context (for example white `specularColor`, `specularWeight` 1, or `coatColor`/`coatIor` when `coatWeight=0`) are not falsely reported as missing mappings.
- **Value rules.** Scalars and colors copy directly; non-finite scalars (NaN/Inf) are refused with a WARN `issue`; a scalar targeting a `float3`/`double3` attribute broadcasts as `(v,v,v)`; if writing a color to a float target fails, the first channel is used as fallback; color/scalar write failures log WARN rather than silently passing. The transfer loop skips `normal_bump`, `displacementScale`, and `displacementTexture`, which dedicated modules handle.
- With V-Ray `useRoughness=0`, reflection, coat and sheen glossiness constants use `1 - x`. Each connected channel gets a `reverse` immediately before its target plug. Roughness mode passes through, and diffuse roughness is never inverted.
- **Anisotropy sign.** Arnold (`specularRoughnessAnisotropy`/`specularAnisotropy`) and RedshiftOpenPBR use unsigned `[0,1]`; V-Ray and RedshiftMaterial use signed `[-1,1]`. A negative source value targeting an unsigned material is a non-critical failure logged as WARN `issues`, losing direction; `rotation` is not converted among any materials.

### 4.6 Alpha Is Luminance Policy

| Renderer | `alpha_is_luminance` | Behavior |
|---|---|---|
| Arnold | `true` (default) | After a successful conversion and committed SG wiring, recursively traces upstream from the target material's actual mapped attributes; when `outAlpha` is used, enables `file.alphaIsLuminance` on the source texture. Skips `opacity`, `displacementScale`, and `displacementTexture` channels. |
| Maya | `true` (default) | No material target, so the policy never triggers. |
| Redshift | `false` | Logs DEBUG before scanning and skips; not counted in `issues`. |
| RenderMan | `false` | Logs DEBUG before scanning and skips; not counted in `issues`. Also skips the fix entirely (DEBUG) when exporting a source material that declares `metallic_model` to a different renderer, protecting shared source `file` nodes. |
| V-Ray | `true` (default) | Same policy as Arnold. |

Tracing follows upstream connections only (depth limit 10) and does not leak downstream into unrelated materials. Successfully enabled nodes log one INFO each; already-enabled nodes log DEBUG; neither counts as `issues`. If an attribute is locked or driven by a connection and cannot be enabled, a WARN is logged and counted in `issues`, while the material still counts as successful. The tool does not unlock or disconnect anything. This mutates shared `file` nodes and can affect other materials using their `outAlpha`; it runs only after material conversion and all SG wiring succeed, and leaves original values untouched on snapshot or commit failure.

## 5. Metallic Compatibility

Metallic compatibility follows four mechanisms: direct mapping, constant approximation, texture approximation, and reverse inference. For joint-model formulas, exact fields, and complete refusal rules, see [Metallic](../reference/CONVERSION.md#metallic) ([Simplified Chinese](../reference/CONVERSION_zh.md#metallic)). The joint path creates no arithmetic, pre-conversion, `PxrMetallicWorkflow`, `PxrArithmetic`, `PxrMix`, compensation, or helper nodes; it writes only target material attributes and connects existing plugs, leaving source `file` nodes and their settings or shared upstream attributes untouched.

### 5.1 Direct Mapping

| Material type | `metallic` behavior |
|---|---|
| `aiOpenPBRSurface` | `baseMetalness` direct transfer |
| `aiStandardSurface` | `metalness` direct transfer |
| `PxrSurface` | No direct metallic attribute; uses the configured `metallic_model` joint path in 5.2–5.4, with every approximation, loss, and rejected inference logging a WARN `issue` |
| `RedshiftMaterial` | `refl_metalness` direct transfer; metallic mapping prerequisite `refl_fresnel_mode=2` (critical if failed) |
| `RedshiftOpenPBRMaterial` | `base_metalness` direct transfer |
| `RedshiftStandardMaterial` | `metalness` direct transfer |
| `VRayMtl` | `metalness` direct transfer |

The other direct mappings have no extra conditions; `PxrSurface` has no direct attribute and uses the joint path configured through `metallic_model` in `PxrSurface.json`.

### 5.2 Constant Approximation

- The model writes the configured Artistic Fresnel mode, model, energy compensation value, constant white edge color, constant metallic value `m`, base color `C`, and base color weight `B` to target material attributes; constant `m` outside `[0,1]` is clamped with a warning. Every approximation logs a WARN issue stating that the Artistic Fresnel parameter mapping is approximate and requires visual review.
- At `m=1`, `B` is unobservable because diffuse gain is zero; near `m=1`, reverse inference is unstable; when `C` is close to `f0`, front reflection loses independent discrimination; `diffuseGain=0` alone does not prove pure metal.
- When `baseColor` is connected and `0 < m < 1`, front reflection uses the linearized whole-image mean instead of per-pixel mixing, losing local reflection texture and making the estimate static; an unreadable mean falls back to constant `f0` with a warning.
- When `baseColorWeight` is connected: connected directly at `m=0`; disconnected with a warning at `m=1` because diffuse gain is zero and `B` is unobservable; for intermediate `m`, replaced by the linearized image mean times `(1 − m)` with a warning; unreadable or invalid weight assumes `B=1` with a warning.
- Non-neutral `opacity`, `transmissionWeight`, and `coatWeight` log extra non-equivalence warnings: cutout `presence` and RGB opacity can differ, glass reflection and refraction use separate controls, and independent coat weight cannot be represented.
- If `baseColorWeight` or `metallic` has an upstream CC, approximation is skipped and reported; an upstream CC chain on `baseColor` first migrates under the CC rules and then serves both target lobes as the base color chain.

### 5.3 Texture Approximation

Only static metallic textures satisfying all of the following conditions participate in statistics: non-interlaced PNG (1-bit/8-bit grayscale or 8-bit RGB), rejecting `tRNS`, animated `acTL`, other PNG formats, and all other image formats; at most 4096 × 4096 pixels, encoded file and decoded scanlines at most 64 MiB each; absolute path; `file` attributes `invert`, `useFrameExtension`, `uvTilingMode`, `alphaGain`, `alphaOffset`, `colorGain`, and `colorOffset` are neutral, and `fileTextureName`, `colorSpace`, and `alphaIsLuminance` are undriven; `colorSpace` recognized as sRGB variants, Raw variants, `ACEScg`, or `scene-linear rec.709-srgb`. sRGB is linearized before averaging, with no gamut conversion; the mean is a whole-image arithmetic mean, not UV-area weighted; the statistics cache belongs to one conversion or batch only, and changing the texture requires reconversion.

- **Direct transparency path:** only when the metallic plug is a verified Raw single-channel grayscale `file.outColorR`, its `outTransparencyR` is recognized by statistics as inverse, and `baseColorWeight` is constant 1. Base color feeds both diffuse and front reflection, `outTransparencyR` drives diffuse gain, and the exponent is chosen between `metal_power` and `mixed_power` from the linear mean against the configured `split` (formulas in [Metallic](../reference/CONVERSION.md#metallic)). The source `file` is not modified. `outTransparencyR` is Maya's `1 − alpha` and is valid only when Alpha equals metalness; a packed RGBA counterexample kept Alpha constant, so that relationship cannot be assumed generally. Every use logs WARN issues stating that low-metalness areas over-reflect base color, local mixing and per-pixel reflection are unavailable, no Rec.709 → ACEScg or other gamut compensation is done, statistics are static, and the exponents come from limited samples.
- **Constant-mean fallback:** when the texture is unreadable or unsupported, the plug is not a verified Raw single-channel `outColorR`, or `baseColorWeight` is not constant 1, `outTransparencyR` is not connected and the constant approximation uses the mean value instead, warning about lost spatial metalness, lost local reflection response, and no response to texture edits; unreadable textures use conservative `m=0`. Shared `file` nodes are never modified.

### 5.4 Reverse Inference

- Reads the source material's model switches, edge color, exponent, base color, face reflection, and weight controls; requires the switches to match the model constants, constant white edge color, and constant exponent, otherwise rejects inference with a WARN issue so no unverified metallic value reaches the target.
- **Constant family:** extracts candidate `m` from the exponent within the configured parameter family and cross-checks face color, base color, diffuse gain, and texture mean; formulas for `B` recovery are in [Metallic](../reference/CONVERSION.md#metallic). At `m=1`, `B` is unobservable and restored as `B=1` with a warning; `diffuseGain=0` with `m<1` recovers `B=0` and warns that zero gain is not evidence of `m=1`; `C` close to `f0` warns of missing independent evidence; near `m=1` it warns of ill-conditioned recovery; inconsistent components or residual above tolerance are rejected. With no history marker, hand-built materials matching the formula are indistinguishable and still warn when matched.
- **Texture family:** verifies the connected `baseColorWeight` is an inverse transparency plug, the exponent matches the texture-mean branch, and face reflection matches the base color connection or constant, then restores canonical `node.outColorR` as metallic, restores base color, and sets base color weight to 1. It always warns that the original metallic output channel cannot be uniquely recovered (for example G, Alpha, and R could all map to the same inverse transparency plug), that the adopted canonical channel requires review, that the shared file stays unchanged, and that forward approximation losses remain.
- A failed or rejected check never infers a metallic value and only logs a WARN issue; it never guesses or writes values.

### 5.5 Builder Behavior

`PxrSurface` appears automatically in Material Builder's target list. Builder builds the normal base color chain; when a metallic texture is supplied it creates a `file` node with `alphaIsLuminance` off and feeds its `outColorR` into the same model (missing metallic defaults to `m=0`; no ramp); all approximations and losses go to `last_build_issues` / `BuildResult.issues`. Batch Builder shares the per-batch texture statistics cache and clears it at batch end.

### 5.6 Validation and Unverified Boundaries

Formal converter acceptance and the seven ambientCG reference renders are recorded in section 12 and [Material verification](../verification/MATERIALS.md) ([Simplified Chinese](../verification/MATERIALS_zh.md)). The `split` boundary and `metal_power` / `mixed_power` exponents come from limited-sample fitting (observed means about `0.50–0.61` and `0.94–1`) and are not a general physical calibration; no claim is made for low metalness, UDIMs, animated textures, arbitrary texture channels, independently varying Alpha, signed inputs, or other lighting. `m=0.5` is the only measured intermediate constant-metalness sample in the reference renders, and some references were produced by scripts outside the formal converter.

## 6. Bump, Normal, and Displacement

### 6.1 Bump and Normal

| Item | Arnold | Maya | Redshift | RenderMan | V-Ray |
|---|---|---|---|---|---|
| Bump node | `aiBump2d` (dedicated) | `bump2d` (shared) | `RedshiftBumpMap` (shared) | `PxrBump` (dedicated) | embedded `VRayMtl` attributes (no dedicated node) |
| Normal node | `aiNormalMap` (dedicated) | `bump2d` (shared) | `RedshiftBumpMap` (shared); also reads legacy `RedshiftNormalMap` | `PxrNormalMap` (dedicated) | embedded `VRayMtl` attributes |
| Mode discriminator | node type directly distinguishes bump / normal | `bumpInterp`: `0` bump, `1` tangent normal, `2` object normal | `inputType`: `0` bump, `1` tangent normal, `2` object normal | node type distinguishes; `PxrNormalMap.orientation=0` | `bumpMapType`: `0` bump, `1` tangent normal, `2` object normal |
| Bump / normal input attribute | `bumpMap` / `input` | `bumpValue` / `bumpValue` | `input` / `input` | `inputBump` / `inputRGB` | `bumpMap` / `bumpMap` |
| Bump / normal scale attribute | `bumpHeight` / `strength` | `bumpDepth` / `bumpDepth` | `scale` / `scale` (legacy extra node uses `scale`) | `scale` / `bumpScale` | `bumpMult` / `bumpMult` |
| Default scale | bump `0.1`; normal `1.0` | same | same | same | same |
| Builder texture source | bump `outAlpha`; normal `outColor` | bump `outAlpha`; normal `outColor` | bump `outColor`; normal `outColor` | bump `outAlpha`; normal `outColor` | bump `outColor`; normal `outColor` |
| Normal space | tangent only (no space switch declared) | tangent / object | tangent / object | tangent only (`orientation=0`; only declared value) | tangent / object |
| Builder default space | tangent | — (no material target) | tangent | tangent | tangent |

Conditions and boundaries:

- **Cross-renderer recognition:** selects configuration by the actual connected bump/normal node type, distinguishing bump vs normal by mode for shared types. A Maya `bump2d` connected to an Arnold material is recognized and read with the Maya configuration. Builder derives bump/normal mode from `channel_options`, defaulting to normal; Builder builds tangent-space normal maps only and exposes no space switch.
- **Object-space downgrade:** an object-space source normal targeting Arnold or RenderMan (which do not expose an object-space switch) logs a WARN issue and lets the target use its default tangent space, without silently guaranteeing space preservation. Maya / Redshift / V-Ray targets preserve object space and the switch value.
- **Missing input:** a source bump/normal without a usable input connection logs WARN `check embedded texture paths` rather than skipping silently. Legacy `RedshiftNormalMap.tex0` empty is skipped; non-empty reads the embedded path, reuses the old node's connected `place2dTexture` (or creates `p2d_{node}`) and creates `file` (`tex_{node}`) using `file.file_source` as the common input.
- **Redshift legacy normal map:** reads and materializes only the `tex0` path and normal mode; it does not carry `repeats`, `wrap`, `uvSet`, `flipY`, or `unbiasedNormalMap`, and sets no color space; the legacy normal is tangent space. Failure creating `file`, writing `fileTextureName`, or connecting any `p2d → file` is ERROR and fails the whole material conversion; newly created nodes stay. Same-renderer reuse picks the actual node type's output (the legacy node's `outDisplacementVector`).
- **V-Ray embedded:** when converting between embedded and dedicated nodes, dedicated→embedded writes values/mode/input to target material `bumpMap` / `bumpMult` / `bumpMapType` and retains the old node; embedded→dedicated creates the target node (`aiBump2d` / `bump2d` / `RedshiftBumpMap` / `PxrBump`, etc.).
- **Builder:** bump/normal is unaffected by the full-chain toggle; uses the `bumpNormal.json` mapping, default scale, and tangent mode; V-Ray writes embedded material attributes. Missing configuration, missing target mapping, or connection failures are recorded in build `issues`, never silently skipped.

### 6.2 Displacement

Displacement belongs to the shading engine and is not part of the material attribute transfer loop. Every SG fed by a source material converts separately; SGs sharing the same source displacement plug and scale reuse one target displacement node, while distinct displacements get separate nodes.

| Item | Arnold | Maya | Redshift | RenderMan | V-Ray |
|---|---|---|---|---|---|
| Displacement node | native `displacementShader` | `displacementShader` (native) | `RedshiftDisplacement` | `PxrDisplace` (real node) | native `displacementShader` |
| Texture attribute | `displacement` | `displacement` | `texMap` | `dispScalar` (scalar) | `displacement` |
| Scale attribute | `scale` | `scale` | `scale` | `dispAmount` | `scale` |
| Output attribute (configured; fallbacks separate) | `displacement` | `displacement` | `out` | `outColor` | `displacement` |
| Builder texture source (direct / full chain) | `outAlpha` / `outAlpha` | — (no material) | `outAlpha` / `outColor` | `outAlpha` / `outAlpha` | `outAlpha` / `outAlpha` |
| Default SG displacement slot | `displacementShader` | `displacementShader` | `displacementShader` | `rman__displacement` | `displacementShader` |

Conditions and boundaries:

- **Output fallback:** after creating the target displacement node, tries the configured output first, then `outDisplacement`, `out`, and `outColor`. No usable output is critical. Scale write failure is a non-critical WARN issue; the node keeps its default.
- **Native ↔ native:** Arnold and V-Ray both use native `displacementShader`, so conversion is skipped (no node created); mismatched slots log a WARN issue. Other sources into Arnold/V-Ray create a new native `displacementShader` node.
- **RenderMan scalar path:** converting into `PxrDisplace` `smart_connect`s the source texture to scalar `dispScalar` (falling back to `outColor` / `outAlpha`), writes `dispAmount`, and connects `outColor` to `rman__displacement` (or the dedicated slot where present). `PxrSurface.json` declares `vector_inputs: ["dispVector", "modelDispVector"]`; connected or non-zero vector inputs on a source `PxrDisplace` log WARN `vector displacement omitted; only scalar displacement is supported`, and only the scalar path transfers.
- **Dedicated slots and transactions:** RenderMan falls back to standard slots when its dedicated slot is missing. A target displacement slot connected to an unrelated node fails critically before any SG rewiring with `refusing to overwrite ... connected to unrelated node ...`, leaving the scene untouched. When the old source displacement is on a different slot, it is disconnected only after the new target connection commits, and only if it belongs to the converted source displacement node. A valid but unconvertible source displacement (target has no displacement config or slots differ) logs a WARN issue.
- **Foreign patterns and failures:** targeting a non-RenderMan renderer, if the source displacement texture's upstream matches RenderMan `native_patterns`, the converter logs WARN and skips that SG's displacement conversion; a failed history query is critical. Source slot read failure, node creation failure, texture connection failure, and unrelated target-slot conflicts are critical; a source displacement node with no texture is skipped and logged, without creating an empty replacement node.
- **Builder:** `displacementTexture` connects `file.file_source` directly in the simple chain, or via `layeredTexture` first in the full chain, into the displacement input; the target SG uses the configured slot, falls back to standard and logs WARN when the dedicated slot is missing; missing displacement config or connection failure goes to `issues`.

## 7. Material Builder and Batch Builder Compatibility

### 7.1 Per-Channel Builder Support

Rows are channels and columns are the 7 materials, describing how Material Builder handles each channel. `Direct` means the created `file` node connects to the mapped material attribute (or via the full chain / node wrapper); `Approximate` means the metalness model; `Unmapped` means the configuration has no mapping for that common attribute and logs a build issue rather than silently succeeding.

| Builder channel (common attribute) | `aiOpenPBRSurface` | `aiStandardSurface` | `PxrSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` |
|---|---|---|---|---|---|---|---|
| BaseColor (`baseColor`) | Direct | Direct | Direct (linked to metalness model) | Direct | Direct | Direct | Direct |
| Transmission (`transmissionColor`) | Direct | Direct | Direct | Direct | Direct | Direct | Direct |
| Reflection (`specularColor`) | Direct | Direct | Unmapped issue | Direct | Direct | Direct | Direct |
| Sheen (`fuzzColor`) | Direct | Direct | Direct | Direct | Direct | Direct | Direct |
| SSS (`subsurfaceColor`) | Direct | Direct | Direct | Direct | Direct | Direct | Direct (`translucencyMode=6`) |
| Emission (`emissionColor`) | Direct | Direct | Direct | Direct | Direct | Direct | Direct (no separate weight attribute) |
| Roughness / Glossiness (`specularRoughness`) | Direct | Direct | Direct | Direct | Direct | Direct | Direct |
| Metallic (`metallic`) | Direct | Direct | Approximate (model; missing texture defaults `m=0`) | Direct | Direct | Direct | Direct |
| Opacity (`opacity`) | Direct | Direct | Direct | Direct | Direct | Direct | Direct |
| Normal / Bump (`normal_bump`) | Direct | Direct | Direct | Direct | Direct | Direct | Direct |
| Displacement (`displacementTexture`) | Direct | Direct | Direct (`PxrDisplace`) | Direct | Direct | Direct | Direct |

Additional rules:

- **Full chain vs simple chain:** `Use Full Builder Pipeline` (on by default) and the `use_full_chain` argument act as follows; turning it off makes every channel direct:
  - **Color channels** (BaseColor, Transmission, Reflection, Sheen, SSS, Emission): when on, create the target renderer's default CC node and a 3-layer `layeredTexture` before the material attribute: `file.outColor → CC input → CC output → layeredTexture.inputs[1].color → layered.outColor → material`. A target without CC config degrades to direct connection. When off: `file.outColor → material attribute`.
  - **Roughness / Glossiness:** when on, creates and configures a `ramp` (stops from `config/builder_naming.json` `ramp_stops`, `file.outAlpha → ramp.vCoord → ramp.outAlpha/outColor → material`); when off, directly `smart_connect(file.outAlpha → material, falling back to outColor)`. Only `specularRoughness` uses the ramp.
  - **Metallic / Opacity:** always direct, never through the ramp; Metallic is owned by the model on materials with `metallic_model` and does not run ordinary direct connection.
  - **Displacement:** when on, goes through a 2-layer `layeredTexture` before the displacement node input; when off, directly `smart_connect(file.file_source → displacement node input)`. For RenderMan, the full chain connects `layeredTexture.outAlpha` to `PxrDisplace.dispScalar` and connects `outColor` to `rman__displacement`/fallback slot.
  - **Normal / Bump:** unaffected by the full-chain toggle; creates nodes per renderer bumpNormal config (V-Ray uses embedded material attributes).
- **Naming and nodes:** node names use `config/builder_naming.json` prefixes/suffixes (material `M_`, `p2d_`, `file` prefix `tex_`, `layered` `lyr_`, `ramp_`, CC `cc_`, bump `bump_`, nrm `nrm_`, disp `disp_`, etc.). Builder creates only Maya `file` + `place2dTexture` texture chains, never renderer-native texture nodes. Every `file` node connects the configured p2d attributes; `is_alpha` channels (roughness, ordinary direct metallic, opacity, bump, displacement) enable `file.alphaIsLuminance`; color files and the normal file do not; the PxrSurface metallic texture file also does not.
- **Builder prerequisites:** material-level prerequisite failures (write failures, etc.) fail the entire material build; per-channel `builder_prerequisites` currently sets V-Ray SSS `translucencyMode=6`, and failure logs an issue while building the rest of the material. Missing or unloadable plug-ins abort the build.
- **Issue reporting:** unknown/unsupported input channels log `<channel>: unsupported builder channel`; supplied input without target mapping logs `<common_attr>: no target attribute mapping`; missing bump/normal or displacement config, ramp stop config/write failure, texture connection failure, metallic input unconsumed by the model, etc. all go to `last_build_issues` / `BuildResult.issues`. `BuildResult` separates `built` from `issues`; a single material throwing in a batch is isolated to that material's result, earlier successes are kept, and the whole batch is one Undo chunk.
- **QSS:** the optional quick select set is named `QS_<material>` and contains the built nodes. A build runs within one Undo chunk.
- **Validation boundary:** per-channel support comes from current configuration and code paths; live Builder tests mainly cover channel topology, texture connections, scene slots, build issues, and undo, not render-appearance acceptance for every material × channel.

### 7.2 Batch Builder Texture Scanning Compatibility

Batch Builder parses filenames with `config/texture_channels.json` and maps them to common attributes:

| Scan channel | Type | Mapped common attribute | Special rule |
|---|---|---|---|
| BaseColor | color | `baseColor` | — |
| Bump | bump | `normal_bump` | Normal takes priority over Bump on conflict |
| Displacement | displacement | `displacementTexture` | Maps to PxrDisplace scalar input |
| Emission | color | `emissionColor` | — |
| Glossiness | float | `specularRoughness` | `invert: true` |
| Metallic | float | `metallic` | Goes through the metalness model on PxrSurface |
| Normal | normal | `normal_bump` | `priority: 1` |
| Opacity | float | `opacity` | — |
| Reflection | color | `specularColor` | Unmapped on PxrSurface; build issue |
| Roughness | float | `specularRoughness` | `priority: 1` (wins over Glossiness) |
| ScatteringColor | color | `subsurfaceColor` | SSS, same as TranslucencyColor |
| SheenColor | color | `fuzzColor` | — |
| TranslucencyColor | color | `subsurfaceColor` | SSS, same as ScatteringColor |
| Transmission | color | `transmissionColor` | — |

Scanning and matching boundaries:

- Configured extensions: `.png`, `.jpg`, `.jpeg`, `.exr`, `.tif`, `.tiff`, `.tx`, `.hdr`; no image metadata is read, only filenames. Ignore keywords: `preview`, `thumb`, `demo`, `render`, `swatch`, `teaser`, `gross`, `hires`, `flat`, `clay`, `sphere`, `cube`, `donut`, `icon`, `logo`.
- Aliases are case-insensitive; longer aliases first; supports whole-token matching, `alias+digits` (`nrm16`→`nrm`, `rough4k`→`rough`), and long words across underscores; short words (≤3 characters) match whole tokens only, with no built-in single-letter table. Single letters entered in Custom Channel Names are ordinary aliases matching anywhere, with no false-positive protection.
- Set-wide keyword: an alias token shared by ≥60% of ≥3 files in the same directory is treated as a set suffix and ignored; if nothing parses after ignoring, the directory falls back to original behavior. This interacts with manual Ignore in Custom Channel Names.
- Custom Channel Names is session-only and never written to disk; entering aliases replaces that channel's defaults, empty lines keep configuration, and tokens in `Ignore` are never channel markers and are stripped from material names. The setting applies through shared `ConfigLoader` to both Batch Builder and Colorspace.
- Bit-depth/resolution grouping, Standalone bit-depth tokens, Include Subfolders, Separate by Directory, Group Resolution Variants, edit/ignore/restore/rename, and skip-conflict behavior occur during scanning; conflicts are chosen by `(bit depth/resolution, priority, lexical filename order)` without reading image metadata. See [User guide](USER_GUIDE.md) ([Simplified Chinese](USER_GUIDE_zh.md)) for UI details.

## 8. Color Correction (CC) Compatibility

### 8.1 CC Nodes, Modes, and Outputs

| Item | Arnold | Maya | Redshift | RenderMan | V-Ray |
|---|---|---|---|---|---|
| Node type | `aiColorCorrect` | `colorCorrect` | `RedshiftColorCorrection` | `PxrColorCorrect` | `VRayColorCorrection` |
| Plug-in | `mtoa` | `lookdevKit` | `redshift4maya` | `RenderMan_for_Maya` | `vrayformaya` |
| Main input / main output | `input` / `outColor` | `inColor` / `outColor` | `input` / `outColor` | `inputRGB` / `resultRGB` | `texture_map` / `outColor` |
| Input mask | None | None | None | `inputMask`: must exist, be undriven, readable, and equal `1.0`; otherwise `unsupported_mask` critical failure | None |
| `output_roles` | `red/green/blue/alpha` → `outColorR/G/B/outAlpha` | same as Arnold | `red/green/blue` → `outColorR/G/B` (no Alpha) | `red/green/blue` → `resultR/G/B` (no Alpha) | `red/green/blue/alpha` → `outColorR/G/B/outAlpha` |
| Recognized source modes | `default` | `default` | `default` (`xsiMode=false, updatedMode=false`); `updated` (`false/true`); `xsiMode=true` unmatched | `default` | `standard` (`lightness_mode=0`); `advanced_gain` (`1` + `adv_exposure_mode=0`); `advanced_fstops` (`1` + `adv_exposure_mode=1`); `advanced_printer` (`2`, unsupported) |
| Modes as target | `default` | `default` | `default` only | `default` | In `target_modes` order: `advanced_gain`, `standard`; `advanced_fstops` source-side only; `advanced_printer` unsupported |
| Target-mode failure | Mode configuration/selection failure and switch write/readback/verification failure are critical. Missing/driven/unreadable source switch, no match, ambiguity, or unsupported source mode are WARN `issues`: no parameter guessing, but target CC creation and wiring still proceed | Same | Same | Same | Same |

Target mode selection rules: a mode covering all non-neutral parameters wins; otherwise the mode with the most representable parameters wins; ties follow `target_modes` order. Algorithm families must match and not be `unknown`; linear contrast needs a pivot matching target `fixed_pivot` or a writable contrast pivot; normalized power-curve contrast needs a positive pivot (RenderMan also requires common contrast ≥0.01; V-Ray `advanced_gain` requires neutral `gamma=1.0` and contrast ≥0.01). `range` applies to native raw values; `accepts` applies to decoded common values. Mappings with `writable: false` only report on source and never write on target; legacy `algorithm: "power"` without a normalized power-curve encoding remains approximate/detection-only. `derived` outputs encode with the main mapping; mappings with `derived` are read and their linked derived attributes verified on source, where missing/driven/unreadable/inconsistent linked attributes fail that parameter with WARN. `target_only` mappings are not read on source.

Maya has no material target, so `colorCorrect` is a source CC recognition configuration only (all its parameters are `writable: false` and detection-only); it is never a material conversion target CC.

### 8.2 Common Parameter Compatibility Matrix

The table lists each common parameter's support. `writable` defaults to true unless detection-only; any non-neutral value rejected by `accepts`, algorithm family, range, or `requires` (source or target) logs a WARN `issue`, while other representable parameters and wiring are retained.

| Common parameter | Arnold `aiColorCorrect` | Maya `colorCorrect` | Redshift `RedshiftColorCorrection` | RenderMan `PxrColorCorrect` | V-Ray `VRayColorCorrection` |
|---|---|---|---|---|---|
| `gain` | Writable: `multiply` (identity RGB) and/or `exposure` (`pow2_stops`); source multiplies both contributions; target writes one exact path and resets the other to neutral. | Detection only: `valGain` broadcast float, `range ≥0`, `writable: false`. | `default`: `level` broadcast float, writable, no configured `range`/`accepts`; `updated` (source only): `level` has `accepts range ≥0`, and `updated` is not a target mode. | Writable: `rgbGain` uniform RGB (`accepts range ≥0`) and/or `exposure`; source multiplies both; target writes one path and resets the other; both require uniform RGB or scalar. | `standard`: unmapped (`not_mapped`); `advanced_gain`: `adv_brightness` broadcast float, `range [-10,10]`, guarded by gamma combination; `advanced_fstops` (source only): `adv_brightness` is `pow2_stops`, `range [-10,10]`. |
| `offset` | Writable: `add` identity RGB, no range guard. | Detection only: `colOffset` identity RGB, `writable: false`. | Unmapped (no offset parameter configured). | Writable: `outputMin` uniform RGB, `accepts range ≥0`; linked derived `outputMax` (`shift_rgb`, `outputMax = outputMin + 1`); missing/inconsistent source derived attribute fails the parameter with WARN. | `standard`: `brightness` broadcast float, `range [-1,1]`; `advanced_gain` / `advanced_fstops`: `adv_offset` broadcast float, `range [-2,2]`; gamma combination requires `offset=0`. |
| `gamma` | Conditional writable: `gamma` identity float, `range ≥0`; `accepts.values=[1.5,2.0]` requires `gain ∈ {1,1.25,2}`, `saturation=1`, `offset=0`, `contrast=1`, `hue=0`; otherwise logs `out_of_scope` / `unsupported_combination` and skips. | Unmapped. | `default`: `gamma` `range [0,100]`, `writable: false` (detection only); `updated` (source only, not target): `range [0,100]`, `accepts.values=[1.5,2.0]` requiring `Level ∈ {1,1.25,2}`, so verified combinations can transfer. | Writable: uniform RGB scalar `uniform_rgb_float` `gamma`, `range ≥0`; non-uniform RGB or `gamma≤0` logs WARN. | `standard`: unmapped; `advanced_gain`: `adv_contrast` identity float `range ≥0.01`, `target_only: true`, `accepts.values=[1.5,2.0]` requiring `gain ∈ {1,1.25,2}`, `offset=0`; derives `adv_base=1`, `adv_brightness=gain^gamma`; `advanced_fstops`: unmapped. |
| `contrast` and `contrast_pivot` | Writable: `contrast` identity float, algorithm `linear`; `contrastPivot` identity float. Linear contrast needs an available pivot compatible with target fixed/writable pivot; sources with `power` algorithm or `writable:false` are rejected with WARN. | Unmapped. | Detection/report only: `contrast` is `scale2_float`, linear, `fixed_pivot=0.5`, native `range [0,1]`, `writable: false`; `updated` is also non-writable and has no dynamic pivot. Target never writes. | Conditional writable: `contrast` is `power_contrast_rgb`, algorithm `power`, native `range [-1,1]`, `accepts range ≥0.01`; `contrastPivot` uniform RGB scalar; power curve requires `contrast_pivot > 0`, with its own contrast/pivot controls separate from `hsv`; interoperates with V-Ray `advanced_gain` under the same guards. | `standard`: `contrast` identity float, algorithm `linear`, `fixed_pivot=0.5`, `range [0,2]`; source pivot must equal 0.5 to write. `advanced_gain`: `contrast` is `power_contrast_float`, algorithm `power`, `range ≥0.01`, `accepts range ≥0.01`, `requires.gamma=1.0`; `adv_base` copies `contrast_pivot` via `parameter_copy`; writes with positive pivot and satisfied guards. Gamma combination and contrast share `adv_contrast` and cannot occupy the same node simultaneously. `advanced_fstops`: identity float, algorithm `power`, `range ≥0.01`, `writable: false` (detection only). |
| `saturation` | Conditional writable: `saturation` identity float, `hsv_scale`, `range ≥0`, `accepts range [0,1]`; writes only `S∈[0,1]`, otherwise WARN. | Detection only: `satGain` identity float, algorithm `unknown`, `range ≥0`, `writable: false`. | `default`: `saturation` identity float, `hsv_scale`, `range [0,65536]`, `writable: false` (detection only); `updated` (source only, not target): same encoding but `accepts range [0,1]`, verified `S∈[0,1]` can transfer; out-of-range WARN. | Conditional writable: `hsv` vector y component `hsv_saturation`, algorithm `hsv_scale`, `accepts range [0,1]`; `hsv` value (z) must be 1; merges hue and saturation into one vector write; non-uniform RGB / non-neutral value logs WARN. | `standard`: `saturation` is `plus_one_float`, `midpoint_scale`, `range [-1,1]`; configured writable, but built-in sources are `hsv_scale` / `unknown`, so cross-renderer algorithm mismatch skips; `advanced_gain` and `advanced_fstops`: `plus_one_float`, algorithm `unknown`, `range [-1,1]`, `writable: false` (detection only). |
| `hue` | Writable: `hueShift`, `hue_degrees` (1 per turn, center 0), algorithm `hsv_rotation`, no hard range; non-neutral transfers. | Detection only: `hueShift`, `hue_degrees` (360 per turn, center 0), `range ≥0`, algorithm `unknown`, `writable: false`. | Detection only: `hue`, `hue_degrees` (360 per turn, center 0), `range [0,360]`, `hsv_rotation`, `writable: false` for both `default` and `updated`. | Conditional writable: `hsv` vector x component as hue turns `hsv_hue_turns` (degrees/360), algorithm `hsv_rotation`; shares `hsv` with saturation (y=saturation, z must 1); non-neutral value logs WARN. | `standard`: `hue_shift`, `hue_degrees` (period 360, center 0), `range [-180,180]`, `hsv_rotation`, writable; `advanced_gain` / `advanced_fstops`: same encoding but `writable: false` (detection only); `advanced_printer`: unsupported. |

Additional notes:

- **Hue encoding:** decodes `degrees = (raw - center) × 360 / period`, encodes `raw = center + degrees × period / 360` and chooses the representative in range closest to neutral; if none exists, reports non-representable with WARN. Redshift hue is detection-only in both modes; Maya and V-Ray advanced modes are detection-only too.
- **Multiple writers for one attribute:** when multiple exact writable paths contribute to the same native attribute (for example RenderMan `rgbGain`/`exposure` gain, V-Ray `advanced_gain` `adv_contrast`), other paths are first reset to their native neutral value before the selected path is written. Derived groups (`outputMin`/`outputMax`, `adv_contrast`/`adv_base`/`adv_brightness`) are validated together; write/readback failure tries recovery first, and unconfirmed recovery is critical `recovery_failed`.
- **`accepts.requires` dependencies:** source parameters with explicit failure (missing, read failure, driven, non-neutral and `writable:false`, rejected by `accepts`, or bad linked derived attributes) do not count as neutral; target parameters referencing them report `unsupported_combination` and are blocked. Explicit neutral values and parameters undeclared by the source mode that have a contract neutral value may use neutral fallback. Neutral `contrast` neither checks nor writes pivot; non-neutral contrast checks the dynamic pivot gate, whose failure blocks contrast and removes associated pivot; `fixed_pivot` uses the constant pivot.
- **Algorithm and range families:** `hsv_scale` ↔ `hsv_scale`, `hsv_rotation` ↔ `hsv_rotation`, linear ↔ linear with compatible fixed/writable pivot, and `power_contrast_rgb` ↔ `power_contrast_float` (same normalized power-curve encoding under guards) are writable. Other cross-family combinations (for example saturation `hsv_scale` → `midpoint_scale`, RenderMan power contrast → Arnold / V-Ray standard linear contrast) report `algorithm_mismatch` / `unsupported_algorithm` / `approximate_rule`, skip that parameter, and retain other parameters and wiring.
- **Output roles:** every relevant source CC output plug (direct/shared downstream edges, intermediate nodes, final material channel, serial CC input) must resolve to a role declared by the target. A missing required role (for example passing an alpha role to Redshift or RenderMan) fails critically with `output_role_missing` before creating any target CC or rewiring, keeps the source network unchanged for rollback, and never substitutes `outColor`/red. Custom configurations without `output_roles` keep legacy same-name output behavior.
- **Input-mask guard:** only RenderMan declares `PxrColorCorrect.inputMask`. As a source, a connected, missing, unreadable, or non-unit mask fails critically with `unsupported_mask` before target CC creation or rewiring, leaving the original network intact.

### 8.3 CC Network Replacement, Sharing, and Transactions

- Detection uses `listHistory` and upstream connection traversal, finding direct CC nodes, arbitrary-depth chains through intermediate nodes (`layeredTexture`, `ramp`, `multiplyDivide`, etc.), and serial CC chains.
- **Cross-renderer** conversion creates and replaces each discovered source CC in place: if the source has an upstream connection, it transfers that connection to the target CC input; otherwise it reads the source constant RGB (including black and Maya nested getAttr shapes), writes the target input, and verifies by readback. Input query/read/write/verify failures are critical. The target CC takes over every downstream signal plug (source material, unselected shared consumers, intermediate nodes, downstream branches, exact component outputs); old CC input and old links are disconnected, while the old CC and intermediate nodes remain. No CC/intermediate clones and no compensation/helper nodes are created.
- **Same-renderer** conversion reuses the existing CC chain unchanged.
- **Sharing and reuse:** within a batch, a shared source CC converts once and is reused in later materials; within a material, a shared source CC creates one target CC. Failed target CCs never enter the reuse cache. Issues deduplicate per material by `(source CC, target renderer, parameter/switch, reason code)`.
- **Cache lifecycle:** `begin_material()` clears material-level issue state while keeping batch reuse cache; `reset()` / `end_batch()` clears reuse and issue caches. The whole batch lives in one Maya Undo chunk. Each material has its own CC edge transaction; on failure only that material's rewired CC edges and old inputs roll back, earlier successful materials remain, and rollback failures go to `rollback_failures`, `reason`, and ERROR logs.
- **Risk warning:** cross-renderer in-place replacement rewrites shared networks and affects unselected consumers; save the scene before converting. Old nodes stay for manual inspection or rollback.

### 8.4 CC Failure Classification

- **Critical (blocks material, rolls back CC edges):** target mode configuration missing/no available mode `mode_configuration_failed`; target mode switch write/readback/verify failure `mode_switch_failed` / `mode_verify_failed`; node creation failure `node_create_failed`; CC input query/read/write/verify/connect failure `input_*`; unsafe input mask `unsupported_mask`; missing output role `output_role_missing`; critical wiring/edge snapshot/redirection/old-input disconnect/output connection failure; unconfirmed derived parameter-group recovery `recovery_failed`.
- **Non-critical WARN `issues` (retains wiring and other parameters):** source switch missing/driven/read failure/no match/ambiguous/unsupported mode (`switch_missing` / `switch_driven` / `switch_read_failed` / `no_mode_match` / `ambiguous_mode` / `unsupported_mode`); source parameter missing, driven, read failure, invalid shape, non-finite, out of range, `not_writable`, `unsupported_algorithm`, `approximate_rule`, target algorithm mismatch, range/`accepts` rejection (`out_of_scope` / `unsupported_combination`), ordinary target parameter write/readback/range failure. Source `input_mask` is only a critical guard and is not part of this list.
- **Fallback when a custom/extension configuration gives a target renderer no CC config:** all bundled renderers have CC config. If a custom configuration leaves a target renderer without CC config, a direct CC with an upstream input is bypassed with WARN `target_cc_missing` (connect failure is critical `bypass_connect_failed`); a direct CC with only a constant input is critical `bypass_input_missing`; multi-hop or serial chains log `unsupported` issue, leave the source network untouched and target material channel unwired, yet the material still counts as successful under `with_issues`. A missing or invalid CC config directory is rejected atomically; source CCs are no longer recognized and ordinary connections are handled without CC-specific rewrites.

## 9. Textures, Color Space, and Upstream Networks

### 9.1 Texture Behavior During Conversion

- **Existing nodes retained:** conversion does not rewrite or copy existing `file` node structures; texture connections migrate through `smart_connect` (direct first, then `outColor`, then `outAlpha` fallback to resolve type incompatibility). Source network texture paths, `colorSpace`, `file` nodes, and shared upstream attributes remain unchanged by default, except when the successful post-commit Alpha Is Luminance fix enables `alphaIsLuminance` under 4.6 (or when the metallic joint path / target renderer policy skips it). The KitBash3D report checked 5,550 texture inputs with paths, color spaces, and Alpha Is Luminance unchanged, and transparency channels restored their original output plug after round-trip.
- **No renderer-native texture-node abstraction:** converter and Builder use Maya `file` + `place2dTexture` chains; they do not create `PxrTexture` or other renderer texture nodes and do not convert upstream nodes of those types. `native_patterns` matches only warn (or skip displacement) without evaluating or rewriting. Texture formats are not restricted to PNG for ordinary conversion; conversion does not read pixels or verify file readability. PxrSurface metallic approximation is the only path that decodes image content (see 5.3).
- **Builder `file` details:** creates one `file` and one `place2dTexture` per channel, connects p2d attributes per configuration, writes the supplied path directly to `fileTextureName`, and sets `alphaIsLuminance` for alpha channels as in 7.1. It reads no image metadata; Batch Builder resolution/bit depth come from filename markers.
- **Displacement upstream:** existing displacement texture inputs connect directly or through Builder chains without copying upstream networks; RenderMan vector inputs warn and do not transfer.

### 9.2 Color Space Auto-Matching

`config/colorSpace.json` defines role aliases and common-attribute role mappings:

| Role | Recognized OCIO/color-space names (`colorSpaces.{role}.aliases`) | Common attribute roles (`commonAttributeRoles`) |
|---|---|---|
| `srgb` | `Utility - sRGB - Texture`, `sRGB - Texture`, `sRGB`, `sRGB Encoded Rec.709 (sRGB)` | `baseColor`, `specularColor`, `transmissionColor`, `subsurfaceColor`, `coatColor`, `fuzzColor`, `emissionColor` |
| `raw` | `Utility - Raw`, `Raw`, `Non-Color`, `Data` | `metallic`, `roughness`, `specularRoughness`, `normal_bump`, `displacementTexture`, `opacity` |

Compatibility rules:

- Matching is driven by a Name Driver (`texture_channels.json` channel `type` maps `color`→`srgb`, others→`raw`) and a Channel Driver (traces downstream from `file` and matches `commonAttributeRoles` plus attribute keywords extended from `config/material/*.json`). Colorspace is a separate tab; material conversion does not automatically modify `file.colorSpace`.
- States are `MATCHED`, `CONFLICT`, `AMBIGUOUS`, `UNMATCHED`, and `INVALID`. Only `MATCHED` applies to `file.colorSpace`; `Apply Selected` / `Apply All Matched` re-match before writing, stale suggestions are counted as `stale` and not written, and the other states are never auto-applied.
- Set-wide keywords (present in ≥60% of files in a directory with ≥3 `file` nodes) are not single-file evidence. When tracing truncates by depth/node budget, channel-only evidence becomes `AMBIGUOUS` (manual confirmation required); complete filename evidence can still be `MATCHED`.
- Manual Colorspace Assignment picks from Maya's actual input spaces and applies only to selected rows without changing matcher rules or config; a utility button sets `ignoreColorSpaceFileRules` on all file nodes.
- Custom Channel Names applies to Colorspace through shared `ConfigLoader`; re-matching before apply accounts for changed aliases/manual Ignore/OCIO availability as stale.
- PxrSurface metallic statistics read `file.colorSpace` with a narrower accepted list (see 5.3); unrecognized, driven, or non-neutral adjustments reject statistics and fall back with WARN, never modifying `file.colorSpace`.

### 9.3 Upstream Networks and Foreign Patterns

- Before attribute transfer, cross-renderer conversion inspects the upstream history (node itself plus history) of every connected attribute. If it matches `native_patterns` declared by a non-target renderer (currently the 8 RenderMan types), it logs WARN `Native pattern <node> (<type>) may not evaluate in <target>`; failed history queries log `Unverified upstream pattern`. These nodes are neither disconnected nor rewritten.
- RenderMan displacement upstream matching `native_patterns` skips that SG's displacement conversion with a warning (see 6.2).
- CC chains are handled separately upstream (section 8); CC nodes are never copied as ordinary texture nodes, and intermediate nodes stay in place.

## 10. Round-Trip Losses and Approximations

### 10.1 KitBash3D Storefronts Round-Trip Measurements

These round-trip statistics come from a scene of 44 Arnold Standard Surface materials (the other 5 source types were generated in memory by converting them), with 44 cases per direction. That validation predates RenderMan configuration and excludes `PxrSurface`. Counts measure only round-trip restoration:

| Source material | Through V-Ray: all checked items restored | Through other targets (each direction) | Main cause |
|---|---:|---:|---|
| `aiOpenPBRSurface` | 0/44 | 44/44 | V-Ray round-trip emission folding loses color/weight, plus missing SSS radius/scale |
| `aiStandardSurface` | 3/44 | 44/44 | V-Ray round-trip disabled-emission color change plus SSS differences |
| `RedshiftMaterial` | 3/44 | 44/44 | same as above |
| `RedshiftOpenPBRMaterial` | 0/44 | 44/44 | emission folding plus SSS radius/scale reset to target defaults |
| `RedshiftStandardMaterial` | 3/44 | 44/44 | disabled-emission color change plus SSS differences |
| `VRayMtl` | same-type skipped | 44/44 | — |

Of 1,320 conversions, 1,109 restored every checked item; the remaining 211 differed only in disabled channels: 205 emission color differences (off static white became black on return; AtlasBanners, AtlasBannersB, and LightsTA kept emission textures) and 88 SSS differences overlapping 82 with emission. Effective emission matched in all 1,320 cases; SSS weights were 0, and scale returned to target default `(1,0.5,0.25)` from `(1,1,1)`. For transparency, AtlasBanners, AtlasBannersB, and LeafAtlas used `outAlpha` or `outColor` of the same texture between Arnold OpenPBR and V-Ray and restored the original plug after round-trip. Those KB3D numbers are historical measurements from before the `emission_scale` multiplier and no-helper conversion changes and were not rerun under the new rules; non-render verification for the new rules is in [Material verification](../verification/MATERIALS.md#emission-conversion).

### 10.2 Loss and Approximation Mechanisms

| Feature/channel | Loss, approximation, or behavior | Consequence/boundary |
|---|---|---|
| Emission (V-Ray folding) | Into V-Ray, combines color × effective weight without creating `multiplyDivide`; static constants and connected color with effective weight 1 convert exactly, static zero weight outputs black, and dynamic weight or other connections needing scaling retain the usable color with per-material WARN. Out of V-Ray, restores weight 0 or target divisor `f` only from static pure black/non-black or a connection. | Round trip cannot restore independent color/weight, disabled texture, or original weight; effective emission matches under exact conditions and other cases retain color with loss warnings (historical KB3D data in 10.1). |
| Emission divisor (OpenPBR / scene settings) | `aiOpenPBRSurface` reads `defaultArnoldRenderOptions.nitsPerUnit` (default 1000); `RedshiftOpenPBRMaterial` selects 683/1000 by `enableUnits` (default 683); dynamic weight cannot be multiplied and keeps its connection with WARN. Unreadable, missing, or invalid settings skip emission writes with WARN without creating nodes or changing global units. | Scene units, lights and preferences are not changed; defaults apply only when the node is missing; dynamic connection multipliers are lost; settings or custom renderers outside `nitsPerUnit`/`enableUnits` need configuration declarations; pixel-level appearance is not guaranteed. |
| Subsurface (V-Ray) | Does not map `subsurfaceRadius` / `subsurfaceScale`; out of V-Ray targets use target defaults; into V-Ray these attributes are not written. Reports the limitation even when SSS is off; active/connected cases log WARN. | Radius/scale lost (KB3D differences occurred even at SSS weight 0); no FastSSS material is created. |
| Roughness/Glossiness | With V-Ray `useRoughness=0`, reflection, coat and sheen glossiness constants use `1 - x`. Each connected channel gets a `reverse` immediately before its target plug. Roughness mode passes through, and diffuse roughness is never inverted. | Returning to V-Ray sets `useRoughness=1` and keeps the inverted connection. |
| Anisotropy sign and rotation | Arnold / RedshiftOpenPBR unsigned `[0,1]`, V-Ray / RedshiftMaterial signed `[-1,1]`; negative to unsigned only WARN; `rotation` never converts. | Direction lost; conversion continues. |
| PxrSurface unmapped channels | Into PxrSurface, `specularWeight` / `specularColor` / `coatWeight` / `coatColor` / `coatIor` / `subsurfaceRadius` / `subsurfaceScale` / `fuzzRoughness` have no target mapping; out of PxrSurface those fields use target defaults. | Non-neutral/connected values log WARN `no target mapping` or limitations; not blocking; no value-by-value round-trip. |
| PxrSurface metallic approximation | Constant/texture forward, reverse inference, transparency path, no gamut conversion, static statistics in section 5. | Approximate parameters, static texture statistics, rejected inference does not write metalness; texture channels may round-trip but appearance is not guaranteed; review renders. |
| V-Ray linear/power contrast and gamma | Advanced gain gamma combination and contrast share `adv_contrast`, cannot coexist on one node; V-Ray standard saturation `midpoint_scale` mismatches built-in `hsv_scale`; advanced saturation/hue `writable:false`. | Non-neutral unrepresentable parameters report and are lost (WARN), retaining other parameters and wiring; no compensation nodes. |
| CC modes and source limits | Redshift target creates only `default`, so `updated` gamma/saturation can transfer out but not back; Redshift/Maya detection-only parameters do not write; V-Ray `advanced_fstops` source only, `advanced_printer` unsupported; unknown source mode does not guess parameters. | Round-trip loses unrepresentable/detection-only parameters; target CC is still created and wired with valid connections. |
| CC roles/masks/derived | Redshift and RenderMan lack Alpha; RenderMan masked input must be 1; RenderMan requires uniform RGB, HSV value=1, `outputMax=outputMin+1`; V-Ray `adv_base` must copy pivot. | Missing required output role or unsafe mask is critical and leaves source untouched; failed uniformity/derived consistency logs WARN and skips that parameter. |
| CC output-role sharing | Cross-renderer in-place replacement rewires all downstream consumers including unselected shared users; old CC/intermediate nodes retained. | Unselected networks affected; save scene; rollback restores only this material's edges. |
| Bump/normal space and legacy nodes | Object-space normal into Arnold/RenderMan downgrades to default tangent with WARN; Redshift legacy `RedshiftNormalMap` materialization keeps only path, not repeat/wrap/uvSet/flipY/unbiasedNormalMap/colorSpace. | Space/UV semantics lost, manual review required; materialization failure fails the whole material conversion. |
| Displacement | RenderMan transfers scalar `dispScalar` only; valued/connected `dispVector`/`modelDispVector` warns omitted; native `displacementShader` native↔native skip / mismatch warns; foreign-pattern displacement skipped. | Vector displacement, slot mismatch, and foreign upstream not round-tripped; textureless displacement skipped without empty node. |
| Texture upstream networks | Does not convert `PxrTexture` and other native texture nodes; CC/intermediate clone rules in section 8; `smart_connect` may choose another output plug. | Cross-renderer native patterns only WARN/skip; target may not evaluate; manual rebuild needed. |
| Alpha Is Luminance | Modifies source `file.alphaIsLuminance` only after successful commit and according to target policy; skips Redshift/RenderMan targets and PxrSurface metallic-model source export. | Shared file mutation can affect other materials; skipped cases do not gain the fix; failures log WARN. |

## 11. Failure Handling, Transactions, and Configuration Boundaries

### 11.1 Results and States

- `ConversionResult` fields: `created`, `converted`, `wired`, `total_sgs`, `skipped`, `reason`, `sg_failures`, `restored`, `wired_before_rollback`, `rollback_failures`; summarized by `summarize_results()`.
- `BuildResult` fields: `material`, `new_material`, `built`, `reason`, `issues`, `failures`; summarized by `summarize_build_results()`.
- Converters share `TransferOutcome` (`ok`, `issues`, `critical`, `unsupported`), where `bool(outcome) == ok`.
- **`unwired`:** material created successfully but all SG wiring failed (`total_sgs > 0 and wired == 0 and bool(sg_failures)`) counts as a failure and is never silently reported as success; a floating material with no SG is not counted as failure. Under "any failure rolls back", `wired` is only `0` or `total_sgs`; `partially_wired` is a retained model capability currently unreachable, and prior successful connections are kept in `wired_before_rollback`.
- **Skipped:** already-target-type or rule-skipped materials count as `skipped`, not failures. SG enumeration failure aborts **before** target material creation, sets `reason`, and counts as failure.
- **Non-critical:** ordinary channel issues, unmapped source values, metalness approximations and rejected inference, parameter-level CC issues, foreign node-pattern warnings, etc. go to `issues`; `converted` remains `True`, summarized as `with_issues` with WARN. They are never swallowed silently and do not turn manual review into failure.

### 11.2 SG Wiring Transaction

1. Before commit, `_snapshot_sg_wiring()` records each SG's current upstream connections for source/target surface and displacement dedicated slots plus standard slots, returning the snapshot and unreadable slots.
2. If the snapshot is incomplete (any slot read failed), conversion aborts before rewiring: `reason = "failed to snapshot shading engine wiring"`, unreadable slots go to `sg_failures`, `wired=0`, `converted=False` (created material counts as `unwired`), scene untouched, new material retained unwired.
3. If a target slot is connected to an unrelated node, conversion refuses before any rewiring with `refusing to overwrite unrelated shading engine connection`: `sg_failures` records the conflict, `wired=0`, `converted=False`, wiring unchanged.
4. With a complete snapshot, commits surface then displacement per SG; disconnects old links only if they belong to the converted source material/source displacement and are on a different slot. Any commit failure rolls back only the `(sg, slot)` pairs actually touched this run; untouched slots are not falsely restored. `restored`, `sg_failures`, and `wired_before_rollback` record recovery; `converted=False`. A locked slot that cannot restore logs ERROR.
5. CC edges share the same material transaction chain: an SG failure also rolls back this material's rewired CC edges. The batch shares one Undo chunk; one Ctrl+Z undoes all changes from the batch, and earlier successful materials remain. Old nodes and SG membership are preserved (KB3D checked 1,320 target-type/surface-wiring cases, 5,578 SG membership records, and original displacement wiring).

### 11.3 Configuration Boundaries

- **Validation levels:** JSON structure, required/unknown fields and types, registry and cross-references validate offline first; Maya entity validation creates temporary nodes to verify `node_type` and attributes (including prerequisites, inversion, displacement, metallic-model attributes, CC input mask, and output roles), and checks `emission_scale` setting attributes on their node type via `attributeQuery(attribute, type=node_type, ...)` for existence and numeric/boolean type. Failures reject the directory. Duplicate `node_type` keeps the first and logs ERROR; duplicate JSON keys in the registry are always errors and reject the whole registry.
- **Extension boundary:** within existing generic capabilities, adding a material means adding `config/material/` JSON (registered non-`native` renderer, `node_type`, `uiPanel_display_name`, `renderer`, attribute mappings and optional `material.emission_scale` declarations); adding a renderer means registering in `config/renderers.json` and adding material plus optional bumpNormal/CC JSON. New Builder channel strategies, CC encodings/algorithms, or renderer-provided texture nodes still require Python and test changes. Registered-but-unused entries do not error; `native` groups may have no material but cannot be `material.renderer`; non-native CC/bumpNormal sections require a matching material config. Field-level JSON details are in the configuration/reference docs; this guide gives only user compatibility conclusions.
- **CLI/GUI operation state:** during batch processing, UI `OperationGuard` rejects cross-tab re-entry and disables submit widgets; scene commands remain on the Maya main thread with no background threads or concurrent scene operations. `processEvents()` never starts a second batch. This does not change conversion/build result semantics but affects batch expectations.
- **Logging:** all failures/warnings go to the unified structured Logger (bounded ring buffer matching the UI model) and can be filtered on the Log tab; log rows with nodes can right-click select nodes (`nodes` is a one-time snapshot, never parsed from message text). Config Validation plug-in-missing groups are SKIP, counted as neither ERROR nor WARN.

## 12. Validation Data, Coverage, and Unverified Scope

### 12.1 Material Conversion and Round-Trip Validation

- **KitBash3D Storefronts (2026-12-16, Maya 2024, MtoA 5.5.6.2, Redshift 2026, V-Ray 7):** source scene had 447 meshes, 44 Arnold Standard Surface materials, 44 shading groups, and 185 file nodes. 30 cross-material directions completed all 1,320 conversions; 6 same-type groups (264 cases) skipped as expected; 1,109 round-trip cases restored every checked item, and 211 differences were only disabled-channel emission color and SSS radius/scale (section 10). Checked 27,450 common static parameters and 5,550 texture inputs; path, color space, and Alpha Is Luminance unchanged; 44 normal chains per group matched source, wiring, tangent mode, and strength; 62 batches each undid in one step; 176 extra direct Arnold Standard/OpenPBR ↔ V-Ray conversions matched the main batch.
- **Coverage boundary:** the report's 5 non-Arnold source types were generated in memory from the 44 materials, so reverse tests do not cover every native Redshift or V-Ray authoring pattern; the report excludes RenderMan and does not validate native Redshift/V-Ray appearance differences. Detailed report: [Material verification](../verification/MATERIALS.md) ([Simplified Chinese](../verification/MATERIALS_zh.md)).
- Round-trip tests check that emission adds no compensation nodes and glossiness does not accumulate inversions. See [material verification](../verification/MATERIALS.md#emission-conversion).
- **RenderMan PxrSurface formal converter acceptance:** seven reference texture sets each with four subjects, two consecutive Arnold → PxrSurface → Arnold rounds, 112 conversions total. Paths, color spaces, and `alphaIsLuminance` preserved, metallic restored to the original file's `outColorR`; only target material and normal nodes were added. First forward results were rendered on XPUCPU (480×270, roughness 0.3, max samples 128, serial, logs confirmed 20 threads each): against existing Arnold references, over 48,524 body pixels and with a 1.021517 calibration gain applied to RenderMan only during analysis, body mean luminance deviations for Metal022, 023, 026, 024, 021, 032, 029 were `+0.62%`, `+1.94%`, `+0.93%`, `−0.01%`, `+0.80%`, `−3.30%`, `−0.37%`; worst single-object mean luminance deviation `+6.57%` (Metal023 cylinder), Metal023 red channel mean `+20.77%` high, Metal029 cube luminance P99 `+36.92%` high. Reverse direction verified wiring only, not rendered acceptance.
- **Other RenderMan reference boundaries:** the seven ambientCG reference comparisons and the m=0.5 constant-base-color texture comparison were produced by scripts outside the formal converter, not an end-to-end converter batch round-trip; they contain no workflow, inversion, math, gamut, or baked-texture helper nodes. All numbers are in-sample measurements; the 0.8 split and 3.15/4.5 exponents are not general physical calibration. See [Material verification](../verification/MATERIALS.md) ([Simplified Chinese](../verification/MATERIALS_zh.md)).

### 12.2 Color Correction Validation

- **Live conversion (latest 2026-12-19, base commit `343894c`):** Maya 2024, Python 3.10.8, MtoA 5.5.6.2, Redshift 2027.1.0, V-Ray 7.40.02, lookdevKit 1.0, OCIO ACEScg. Read-only client scene; converted only 203 `RedshiftMaterial` (8 `RedshiftStandardMaterial` excluded), with Arnold and V-Ray each in a separate process from the original scene; scene/reference hashes unchanged, not saved, not rendered. Results: Arnold `aiOpenPBRSurface` 203/203 material and SG wiring success, 49/49 CC effective gain readback, 0 failures, 1 material with issues; V-Ray `VRayMtl` 203/203, 49/49, 0 failures, 37 materials with issues (36 expected Saturation `unsupported_algorithm` + 1 Contrast `not_writable`). Historical 2026-12-17 issues were 46/41; causes differ and cannot be compared directly. Material conversion stage took about 2.24 s / 2.27 s (excluding Maya startup/load/diagnostics; not a performance promise). 53 source CCs identified, 49 converted, 4 serving only excluded materials left untouched; `Gamma=1.5 / Level=1.25` read back correctly in both Arnold and V-Ray, including V-Ray gamma derived group.
- **Other live results:** in-place CC replacement retained old CC, target CC took over upstream input and redirected downstream, intermediate `layeredTexture` stayed in place uncloned, one `outColorR` component path per converted material converted correctly, no compensation/helper nodes added; shared CC, serial CC, and constant inputs verified in synthetic real Maya scenes. Cross-stage failure propagation covered 6 main and 8 supplementary cases showing neutral/non-writable/driven/read-failure/missing properties block dependent gamma writes while keeping valid gain and wiring; `read_failed` and `missing_attribute` used local fault injection. Client scene had no displacement connections, so it does not validate live displacement conversion; preview renders were only output-pipeline checks (Arnold magenta outline, V-Ray near black) and cannot be used for appearance, lighting, or pixel acceptance.
- **Three-renderer color card (24 ACEScg ColorChecker 2014 patches against Redshift 2027.1.0 `updated`):** acceptance criterion is max absolute per-channel linear RGB error ≤ `0.05` (inclusive, unrounded comparison). Direct bypass max difference `< 0.00005` on both ends; Redshift default CC vs bypass is about `0.00293` and is not deducted.

| Redshift `updated` input | Arnold candidate and max error | V-Ray candidate and max error |
|---|---|---|
| Saturation 0.7, Level 2 | Saturation 0.7, Multiply 2: **0.00580 pass** | Advanced Gain 2, Saturation −0.3: **0.18616 fail** |
| Contrast 0.1 | Contrast 0.2, center 0.5: **0.21662 fail** | Standard Contrast 0.2: **0.21662 fail** |
| Gamma 1.5, Level 1.25 | Gamma 1.5, Multiply 1.25: **0.00316 pass** | Advanced Contrast 1.5, Base 1, Gain 1.25^1.5: **0.00316 pass** |

- **Synthetic board (30 additional inputs: 23 regular 0–1, 5 HDR, 2 with negative components; contrast row uses fitted line center 0.5, slope about 0.784):** Arnold saturation max errors `0.00053` / `0.00075` / `0.56016`; V-Ray saturation `0.30016` / `1.05000` / `0.64016`; Arnold / V-Ray linear contrast `0.16896` / `2.81790` / `0.47716` (Arnold) and `0.16896` / `2.81790` / `0.32047` (V-Ray); Arnold gamma `0.00043` / `0.00076` / `0.67751`; V-Ray gamma `0.00043` / `0.00076` / `0.42751`. Range basis: Arnold saturation 1.5 reaches 0.30 max error on regular patches, so only `S∈[0,1]` desaturation is enabled; V-Ray saturation and both contrast rules continue to warn; negative inputs are outside mapping guarantees, and unknown texture pixels are assumed non-negative without scanning images. Segmented contrast curves remain an unverified future approach; no helper nodes are inserted currently.
- **RenderMan PxrColorCorrect cross-renderer evidence (Maya 2027 / RenderMan 28.0):** 24 synthetic ACEScg cards compared bidirectionally with Arnold, Redshift updated, and V-Ray; each link scores max absolute error over 72 unrounded linear RGB channel means, without clipping or bypass subtraction; 34 of 42 links pass ≤0.05, passing max error `0.000737`. Summary: RenderMan ↔ Arnold passes gain, offset, gamma, saturation, hue, exposure; rejects contrast and pivot at `0.500000` each; RenderMan ↔ Redshift updated passes gain, gamma, saturation, hue; rejects contrast `0.684328`; RenderMan ↔ V-Ray passes gain, offset, gamma, contrast, pivot, hue, exposure; rejects saturation `0.098738`. Scalar conversions used equal-component uniform RGB controls; V-Ray bidirectional contrast conversion requires positive input and pivot. That evidence cannot prove arbitrary combinations, signed inputs, masks, or independent Alpha equivalence; formal converter guards declared in JSON may be narrower than the reference table. Full conditions, methods, tables, and limits: [Color-correction verification](../verification/COLOR_CORRECTION.md) ([Simplified Chinese](../verification/COLOR_CORRECTION_zh.md)).

### 12.3 Coverage and Unverified Overview

| Area | Existing validation coverage | Unverified / cannot extrapolate |
|---|---|---|
| Six non-RenderMan material types | KB3D 30 directions, 1,320 conversions, round-trips, texture/normal checks, undo; 176 extra Arnold Standard/OpenPBR ↔ V-Ray | The other 5 source types were generated in memory from Arnold, not all native Redshift/V-Ray authoring patterns; excludes RenderMan |
| `PxrSurface` material conversion | Arnold ↔ PxrSurface 7 texture sets × 4 subjects × 2 rounds = 112 conversions; paths/color spaces/alpha preserved; forward XPUCPU render means/deviations | Other material directions (PxrSurface ↔ Redshift/V-Ray) configured but no batch live/render acceptance; reverse verified wiring only, not rendered; no long-term PxrSurface live UI validation |
| PxrSurface metalness | Unit tests for constant/single-channel PNG models; reference render numbers and 28/28 round-trip file channel restoration; Builder/Batch tests | 0.8 split/exponents fitted on limited samples; no extrapolation to low metalness, UDIM, animation, arbitrary channels, independent Alpha, signed inputs, other lighting; some references produced outside converter; static statistics require reconversion |
| CC live | RedshiftMaterial → Arnold OpenPBR, V-Ray: 203/203, 49/49 CC, issue classes, CC replacement and failure propagation | No live render; not every source/target pair in live scenes; client scene had no displacement connections; previews unusable for appearance acceptance |
| CC color card | Redshift updated vs Arnold/V-Ray 24 patches and 30 synthetic inputs; RenderMan PxrColorCorrect vs Arnold/Redshift updated/V-Ray 42 links | Only measured mappings/combinations; no arbitrary combos, negative values, independent Alpha, masks; unknown texture pixels assumed non-negative; Advanced Fstops source decode only, Printer Lights unsupported |
| Bump / displacement / Builder | Unit and mayapy integration tests cover node mappings, dedicated slots, transactions, Builder channels, removed assets, etc.; RenderMan live tests cover PxrSurface Builder/CC/bump/displacement/slots/alpha policy without rendering | Automated tests do not render appearance; not all material × channel render pixel equivalence; RenderMan Builder lacks live material-scene acceptance |

## 13. Related Documents

- Project home: [English](../../README.md) · [简体中文](../README_zh.md)
- User guide: [English](USER_GUIDE.md) · [简体中文](USER_GUIDE_zh.md)
- Material conversion reference: [English](../reference/CONVERSION.md) · [简体中文](../reference/CONVERSION_zh.md)
- Color-correction reference: [English](../reference/COLOR_CORRECTION.md) · [简体中文](../reference/COLOR_CORRECTION_zh.md)
- Material verification: [English](../verification/MATERIALS.md) · [简体中文](../verification/MATERIALS_zh.md)
- Color-correction verification: [English](../verification/COLOR_CORRECTION.md) · [简体中文](../verification/COLOR_CORRECTION_zh.md)
