# Material Conversion Specification

**English** | [简体中文](CONVERSION_zh.md)

[Project home](../../README.md)

This document specifies how the Material Converter translates a source Maya material network into a configured target material through the universal PBR attribute format. Every renderer follows the same mechanisms; renderer names appear only as values in configuration tables. Attribute names, node types, renderer identifiers, and renderer policies come from JSON configuration rather than Python branches.

Related references:

- Configuration and validation: [Configuration reference](CONFIGURATION.md) | [配置参考](CONFIGURATION_zh.md)
- Color correction conversion: [Color-correction conversion](COLOR_CORRECTION.md) | [颜色校正转换](COLOR_CORRECTION_zh.md)
- Compatibility and known limitations: [Compatibility](../guide/COMPATIBILITY.md) | [兼容性与已知限制](../guide/COMPATIBILITY_zh.md)
- Experimental conditions, results, and scope: [Material verification](../verification/MATERIALS.md) | [材质验证](../verification/MATERIALS_zh.md)

---

<a id="conversion-flow"></a>

## Conversion Flow

```text
source material attributes and connections
    -> [source material config] -> universal attributes
    -> [target material config] -> target material attributes and connections
```

`config/material/common.json` defines the universal attributes. `config/material/<NodeType>.json` maps them to native Maya attributes. `config/renderers.json` supplies renderer-level policy, and `config/bumpNormal.json` and `config/colorCorrection/` provide the specialized mappings.

### Configured material types

The table uses the short column names used throughout this document:

- **aiOpenPBR** = `aiOpenPBRSurface`
- **aiStd** = `aiStandardSurface`
- **RS Material** = `RedshiftMaterial`
- **RS OpenPBR** = `RedshiftOpenPBRMaterial`
- **RS StdMat** = `RedshiftStandardMaterial`
- **VRayMtl** = `VRayMtl`
- **PxrSurface** = `PxrSurface`

| Material config | Renderer ID | Plugin | Display name | Material suffix |
|---|---|---|---|---|
| `aiOpenPBRSurface` | `arnold` | `mtoa` | Arnold OpenPBR Surface | `aiPBR` |
| `aiStandardSurface` | `arnold` | `mtoa` | Arnold Standard Surface | `aiStd` |
| `RedshiftMaterial` | `redshift` | `redshift4maya` | Redshift Material | `rsStd` |
| `RedshiftOpenPBRMaterial` | `redshift` | `redshift4maya` | Redshift OpenPBR | `rsPBR` |
| `RedshiftStandardMaterial` | `redshift` | `redshift4maya` | Redshift Standard Material | `rsStdMat` |
| `VRayMtl` | `vray` | `vrayformaya` | V-Ray | `vray` |
| `PxrSurface` | `renderman` | `RenderMan_for_Maya` | RenderMan PxrSurface | `pxrSurf` |

The `material.short_name` suffix is used only for the converted **material** name, `{source}_{short_name}` (falling back to `converted` when empty); Maya may uniquify it. Other node names are listed in their mechanism sections.

### Universal attribute groups

| `common.json` section | Universal attributes |
|---|---|
| `base` | `baseColor`, `baseColorWeight`, `metallic`, `roughness` |
| `specular` | `specularWeight`, `specularColor`, `specularRoughness`, `specularAnisotropy`, `ior` |
| `transmission` | `transmissionWeight`, `transmissionColor` |
| `geometry` | `normal_bump`, `opacity`, `thinWalled` |
| `subsurface` | `subsurfaceWeight`, `subsurfaceColor`, `subsurfaceRadius`, `subsurfaceScale` |
| `coat` | `coatWeight`, `coatColor`, `coatRoughness`, `coatIor` |
| `fuzz` | `fuzzWeight`, `fuzzColor`, `fuzzRoughness` |
| `emission` | `emissionWeight`, `emissionColor` |
| `displacement` | `displacementScale`, `displacementTexture` |

`normal_bump`, `displacementScale`, and `displacementTexture` are skipped by the main attribute transfer loop and handled by the bump/normal and displacement converters. Color correction is not a universal attribute: it is an upstream utility chain discovered and replaced by the color-correction converter. When either side declares `material.metallic_model`, `metallic`, `baseColor`, and `baseColorWeight` are also removed from ordinary attribute transfer and handled jointly.

### Per-material pipeline

1. Identify the source node type and load the source and target material configs. Missing or unknown configs fail the material.
2. Collect source values and the first incoming connection for every mapped common attribute, plus the mapped `normal_bump` attribute. Collection is read-only with respect to the source network. Query/read failures are logged as warnings and surface as transfer issues.
3. Resolve configuration-declared `material.limitations` between the two configs and report active limits as material issues; inactive limits are informational.
4. Enumerate shading engines from the source material's configured output attribute (`material.output`, default `outColor`) with `listConnections(..., type="shadingEngine")`, preserving order and removing duplicates. Enumeration failure aborts **before** creating the target material with reason `failed to enumerate shading engines`.
5. Create the target material with `cmds.shadingNode(..., asShader=True)`. Set `created = true`; the new material stays in the scene even if later steps fail.
6. Apply material-level target prerequisites. Failure is critical and aborts with reason `failed to apply prerequisites`.
7. Branch by renderer identity. Batch conversion skips a material whose source node type already equals the target node type before this pipeline; the same-renderer branch below covers different material types of the same renderer.
   - **Same renderer:** reuse the existing bump/normal node on the target material, leave upstream chains (including color correction) untouched and attach directly to their existing output plugs, and do not convert displacement.
   - **Different renderers:** collect upstream color-correction chains, convert bump/normal nodes, transfer attributes (including in-place CC replacement), and prepare displacement nodes/plans without touching any shading engine.
8. Any critical failure in bump/normal conversion, attribute transfer, prerequisite handling, or displacement preparation aborts before any shading-engine rewiring. The reason names the failing stage.
9. Commit the surface and displacement wiring as one shading-engine transaction (see [Shading Engine Wiring](#shading-engine)).
10. Only after the whole conversion and shading-engine commit succeed, run the Alpha Is Luminance adjustment when its policy and source guard allow it (see [Texture Sharing and Alpha Is Luminance](#texture-sharing)); its failures are non-critical issues.

New nodes created before a failure are retained for inspection. Old source materials, bump/normal nodes, color-correction nodes, and displacement nodes are never deleted by conversion. Per-material failures in a batch are isolated; see [Transactions, Rollback and Undo](#transactions-undo).

### Color-correction chains in the pipeline

A color-correction (CC) chain is found by reading each connected material attribute, querying `listHistory(start, future=False, pdo=True)`, and recursively following actual incoming plug connections. This discovers direct CCs, CCs behind intermediate nodes, and serial CC chains. Same-renderer conversions do not replace CCs. Cross-renderer conversions replace each configured source CC in place before wiring the target channel:

1. Snapshot outgoing signal connections and the old input before mutation; resolve every required output role before creating or changing anything.
2. Create one target CC per source CC (or reuse the batch conversion of a shared source CC). Write target mode switches in `when` order and verify them; write representable common parameters in `params` order with readback/range checks and derived outputs. Write or transfer the target CC input: an existing upstream connection is transferred, otherwise the source constant RGB is written and read back.
3. Redirect every downstream signal edge from the source CC to the replacement at the same role, including the source material, unselected materials sharing the CC, intermediate nodes, downstream branches, and exact component/alpha outputs. Disconnect the replaced node's old input, connect the final output to the target material channel, and retain the old CC node and all intermediate nodes. No CC compensation or auxiliary nodes are inserted.
4. A configured `input_mask` must be unconnected, present, readable, and equal to `1.0`; otherwise replacement fails critically with `unsupported_mask` before any target CC is created or source edges are changed.
5. A target CC config that declares `output_roles` must provide every required role (`red`, `green`, `blue`, `alpha`, or the main RGB output). A missing role fails critically with `output_role_missing` before target CC creation and edge changes. Configs without `output_roles` keep the legacy same-named output attribute behavior.

A target renderer with no CC config has three outcomes: a direct CC with an upstream input is bypassed by connecting the raw input to the target material attribute with WARN `target_cc_missing`; a direct CC with only a constant input fails critically with `bypass_input_missing`; an indirect or serial chain is left untouched and its target channel unwired with a non-critical unsupported issue. A failed bypass connection is critical `bypass_connect_failed`. If the whole CC config directory is rejected at load time, CC nodes are not recognized and connected upstream plugs are transferred as ordinary connections. Mode/parameter details, encodings, output roles, and CC-specific failure codes are specified in [Color-correction conversion](COLOR_CORRECTION.md). **Cross-renderer replacement mutates the original scene network and can affect unselected materials sharing a CC; save the scene before converting.**

### Configuration loading boundary

An invalid `renderers.json` rejects the registry and prevents publication of material, bump-normal, and CC configs that depend on it; valid non-renderer configs still load. Material configs with unknown or native-group renderers, duplicate `node_type` (first in sorted filename order wins), or invalid conversion rules are not published and are logged as errors. A target renderer with no CC config, missing bump-normal config, and missing material config each follow the failure or degradation rules described in their sections. Field syntax and validation belong to [Configuration reference](CONFIGURATION.md).

---

<a id="weights"></a>

## Weights, Values, and Channel Rules

<a id="no-helper-rule"></a>

Beyond target materials and replacement nodes (Normal/Bump, Displacement, CC, etc.), Converter only allows `reverse` for connected glossiness-to-roughness conversion. Emission, weight folding and other compensation cannot add nodes or edit shared inputs. Compute constants directly, preserve usable connections and report losses via WARN and `issues` per material. Keep old nodes and leave Builder construction unchanged.

### Color/weight pairs and black auto-zeroing

`config/material/common.json` declares the color/weight pairs:

`baseColor/baseColorWeight`, `specularColor/specularWeight`, `transmissionColor/transmissionWeight`, `subsurfaceColor/subsurfaceWeight`, `coatColor/coatWeight`, `fuzzColor/fuzzWeight`, `emissionColor/emissionWeight`.

For each pair mapped on both sides, if the source color and weight are both unconnected, the color value is exactly `(0, 0, 0)`, and the weight value is greater than `0`, the collected weight is changed to `0` before normal attribute transfer. This is an in-memory source-value adjustment and does not write the source material; it logs an INFO entry. The joint metallic path reads its inputs before this pass, so a black color consumed by `metallic_model` is not auto-zeroed by this rule.

### Independent color and weight, folded color, and emission multiplier

A material config may declare `material.fold_weight` for a common color attribute. Schema validation requires that color to be mapped, that its paired weight be unmapped, and that the pair exist uniquely in `common.json`. The current config declares `emissionColor` as folded for `VRayMtl`. The converter never creates a `multiplyDivide` or any helper node for weight folding; when one side declares folding it follows the rules below, and emission channels additionally apply the `material.emission_scale` divisor multiplier `f = D_target / D_source` (see [Emission](#emission) and [`emission_scale` in the configuration reference](CONFIGURATION.md#material-emission-scale)):

| Source representation | Target representation | Behaviour |
|---|---|---|
| Independent color + weight | Independent color + weight | Preserve color; write static weight as `W × f` (never clamped to 1); keep dynamic weight connections and report the unapplied multiplier as a WARN issue when `f ≠ 1` |
| Independent color + weight | Folded color | Directly write the finite static component product `C × W × f`; static weight `0` outputs black even with a connected color. When the color is connected and its effective weight `W × f = 1`, pass the color connection and CC exactly; otherwise retain the usable color (write a static color unchanged, or transfer a connected color/CC to the target folded plug) and log per-material WARN issues for the unfolded weight, unapplied multiplier, or lost dynamic driver (a static color with a dynamic weight keeps the static color and reports the lost driver) |
| Folded color | Independent color + weight | Copy the color; derive target weight `0` for static pure black and `f` for other constants or connected color (equivalent `f = 1` for non-emission pairs). A connection whose current frame is zero keeps its driver. |
| Folded color | Folded color | Write constant color as `C × f`; keep connected color and log a WARN issue for the unapplied multiplier when `f ≠ 1` |
| Same representation on both sides without folding | Same | Ordinary direct mapping; emission weight or folded color still applies `f` once |

For non-emission color-weight pairs the multiplier is `1`: independent to folded computes static constants directly, zero static weight sets black, a connected color with weight `1` passes exactly, and all other cases retain the usable color and report the unapplied weight or dynamic driver. Folded to independent derives weight `0` for missing color data or static pure black, and `1` for connected or non-black constant color. Static black auto-zeroing runs first without writing back to the source material, and converted materials are never scaled twice. Folded round trips cannot restore original independent factors or a muted texture; they preserve recorded effective emission or report the documented degradation warnings.

### Value and connection transfer

- **Collection:** only the first incoming connection (`source=True, destination=False, plugs=True`) is recorded; a connected plug has no numeric value. Plug existence and `getAttr` failures are logged and become transfer issues.
- **Connections:** `smart_connect` first returns success if already connected, then tries direct `connectAttr(src, dst, force=True)`, then `{src_node}.outColor -> dst`, then `{src_node}.outAlpha -> dst`. A failed connection logs WARN and becomes a non-critical issue. Each fallback replaces the original output plug with the named source-node output. CC redirection of existing downstream edges uses direct `connectAttr` to preserve exact output roles; the final target channel connection uses the normal connection path.
- **Scalars:** copied directly. Non-finite floating values (`NaN`/`Inf`) are refused with a WARN issue because Maya would accept them silently. A target attribute whose Maya type is `float3` or `double3` receives `(v, v, v)`. Source inversion converts a finite scalar to `1 - x` before writing.
- **Colors:** a tuple/list of length at least three is written through `setAttr`; if that fails, the first channel is written as a scalar fallback. Values that are neither scalar nor a color of at least three components are rejected with a WARN issue.
- **Missing target plug:** if the target plug does not exist or cannot be queried, a non-critical issue is recorded and that attribute is skipped. A mapped target attribute prerequisite is applied only when that common attribute is processed; prerequisite failure is critical and fails the whole material.

### Target prerequisites

`material.prerequisites` are written once on the newly created target material; `attr.prerequisites` entries are written when the named universal attribute is processed. For prerequisites and inversion, conversion reads only `material.prerequisites`, `attr.prerequisites`, and `material.invert`; `material.builder_prerequisites` is reserved for Material Builder.

| Material config | Scope | Attribute | Value |
|---|---|---|---|
| `RedshiftMaterial` | material | `refl_brdf` | `1` |
| `RedshiftMaterial` | material | `coat_brdf` | `1` |
| `RedshiftMaterial` | `metallic` | `refl_fresnel_mode` | `2` |
| `VRayMtl` | material | `useRoughness` | `1` |
| `VRayMtl` | material | `reflectionColor` | `[1, 1, 1]` |
| `VRayMtl` | `subsurfaceWeight` | `translucencyMode` | `6` (new SSS) |

`sssOn` is V-Ray's Legacy SSS switch, not a general SSS enable; conversion does not set it. `material.builder_prerequisites` in the current `VRayMtl` config (`subsurfaceColor -> translucencyMode=6`) is not used by conversion.

### Declared limitations

Each `material.limitations` entry names a channel group, one or more missing controls in that group, an `active_when` common attribute that must be mapped, and a message. A notice is generated only when one side lacks at least one listed mapping while the other side maps it. It is active when the source `active_when` control is connected, has a non-zero or unreadable value, or any listed lost control is connected. An active notice is a WARN and is appended to `result.issues`; an inactive notice is INFO and is logged once per batch. Only controls absent on the limited side and present on the other side are listed as missing.

| Material config | Channel | Missing controls | `active_when` | Message |
|---|---|---|---|---|
| `VRayMtl` | `subsurface` | `subsurfaceRadius`, `subsurfaceScale` | `subsurfaceWeight` | `Limited SSS support. Review scattering settings.` |
| `PxrSurface` | `subsurface` | `subsurfaceRadius`, `subsurfaceScale` | `subsurfaceWeight` | `Review mean free path and scene units.` |
| `PxrSurface` | `fuzz` | `fuzzRoughness` | `fuzzWeight` | `Cone angle and roughness are not interchangeable.` |

Declared target limitations also suppress the generic unmapped-source-value issue for those attributes.

### Unmapped source values

When a universal attribute has no target mapping and is not declared in target limitations, a non-neutral source value is reported as a WARN issue `{attribute}: no target mapping; source value omitted`. Non-neutral means a connection, a non-zero finite scalar, or a color with any non-zero component. A neutral attribute is logged at DEBUG and skipped without an issue. On the joint metallic path, neutral suppression additionally treats an unconnected `specularWeight`/`specularColor` value of `1` or `(1, 1, 1)` as neutral, and `coatColor`/`coatIor` as neutral when the source `coatWeight` is an unconnected constant `0`.

---

<a id="metallic"></a>

## Metallic

### Direct metallic mapping and the configured model

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `metallic` | `baseMetalness` | `metalness` | `refl_metalness` | `base_metalness` | `metalness` | `metalness` | `—` (replaced by `metallic_model`) |

For materials with a direct mapping, `metallic` transfers like other scalars; `RedshiftMaterial` additionally applies its `refl_fresnel_mode = 2` attribute prerequisite when metallic is processed.

Instead of a direct `metallic` mapping, a material config may declare `material.metallic_model`. Schema validation requires `baseColor` and `baseColorWeight` to be mapped directly, forbids a direct `metallic` mapping, requires six distinct native plug names (`mode_attr`, `model_attr`, `energy_attr`, `face`, `edge`, `exponent`), finite numeric values (`mode_value`, `model_value`, `energy_value`, `f0`, `split`, `dielectric_power`, `metal_power`, `mixed_power`) with integer `mode_value`/`model_value`, `f0`/`split` in `[0, 1]`, positive powers, and distinct dielectric and metal powers. The current configured model is:

| Field | Current value |
|---|---|
| `mode_attr` / `mode_value` | `specularFresnelMode` / `0` |
| `model_attr` / `model_value` | `specularModelType` / `1` |
| `energy_attr` / `energy_value` | `specularEnergyCompensation` / `1` |
| `face` / `edge` / `exponent` | `specularFaceColor` / `specularEdgeColor` / `specularFresnelShape` |
| `f0` | `0.04` |
| `dielectric_power` / `metal_power` | `4.2` / `3.15` |
| `mixed_power` | `4.5` |
| `split` | `0.8` |

This is a configuration table, not a separate conversion algorithm per renderer: any material config that declares `metallic_model` uses the same code.

### Joint metallic path

When **either** the source or target config declares a non-empty `metallic_model`, conversion treats `metallic`, `baseColor`, and `baseColorWeight` as one joint path:

- If the source config declares the model, reverse inference extracts metallic-family overrides first (see below). If the target also declares a model, the resulting inputs are approximated on the target.
- If the target config declares the model, `apply_metallic` writes only target material attributes and connects only existing scene plugs. It creates no helper, arithmetic, pre-conversion, mixing, or compensation nodes, and it does not edit source `file` nodes or shared upstream attributes.
- If the source `baseColor` has a CC chain, that chain is converted first and the replacement output feeds both the diffuse color and the specular face. If `metallic` or `baseColorWeight` has an upstream CC chain, that channel is removed from the approximation with a WARN issue (`driven correction cannot be approximated safely`); the ordinary transfer loop then applies where a target mapping exists, and an unmapped non-neutral metallic value is reported.
- On the joint path, non-neutral or connected `opacity`, `transmissionWeight`, and `coatWeight` each produce an explicit WARN issue noting that cutout presence and RGB opacity, glass reflection/refraction controls, or independent coat weight are not equivalent.
- The joint metallic path allows glossiness reversal. Weight folding still forbids helper nodes.
- Cross-renderer export from a source config with a non-empty `metallic_model` skips the Alpha Is Luminance adjustment to avoid modifying shared source textures (see [Texture Sharing and Alpha Is Luminance](#texture-sharing)).

### Forward approximation formulas

Let `m` be metallic in `[0, 1]`, `C` the base color RGB, `B` the base-color weight, and `f0 = model.f0`. A constant or configured model first writes the configured mode/model/energy values and a constant white edge color `(1, 1, 1)` on the target material. The target mapping attributes receive:

```text
diffuseColor        = C                                  (set or connected)
diffuseGain         = B × (1 − m)
specularFaceColor   = f0 × (1 − m) + C × m
specularFresnelShape = dielectric_power + (metal_power − dielectric_power) × m
```

With the current config the exponent is `4.2 − 1.05 × m`. A non-number metallic value skips approximation with a WARN issue; a finite constant outside `[0, 1]` is clamped with a WARN issue. Every constant approximation appends a WARN issue naming `m`, `B`, and the exponent and stating that the Artistic Fresnel parameter mapping is approximate and requires render review. At `m = 1` with a constant weight, a further issue states that `B` is unobservable in the target.

Connected-input behaviour when `m` is constant:

- **Connected `baseColor`:** `diffuseColor` keeps the connection or constant. For `m = 0` (within `1e-4`), the specular face is set to constant `(f0, f0, f0)`. For `m = 1` (within `1e-4`), the same source `baseColor` plug is also connected to the specular face. For intermediate `m`, texture statistics of the connected `baseColor` supply its linearized whole-image mean; the face is set to `f0 × (1 − m) + mean(C) × m` with a WARN issue that local reflection texture is lost and the estimate is static. If statistics cannot be read, the face falls back to constant `f0` with a WARN issue.
- **Connected `baseColorWeight`:** at `m = 0` the weight connection is connected directly to `diffuseGain`. At `m = 1` the gain is zero and the weight is unobservable, so the connection is dropped, the target gain is set to `0`, and a WARN issue is emitted. For intermediate `m`, the weight texture's linear scalar mean is multiplied by `(1 − m)` and written as a static value, with WARN issues for spatial loss and static estimation; if the mean cannot be read, `B = 1` is assumed and reported. Invalid constant weight also assumes `B = 1` with a WARN issue.

### Texture statistics for single-channel metallic textures

Texture statistics are read-only and support only direct outputs of a `file` node (`outColor`, `outColorR`, `outColorG`, `outColorB`, `outAlpha`) in the verified static PNG subset. The reader rejects anything else and never treats a packed RGB mask or an independent alpha channel as inverse metalness:

- **Image constraints:** static absolute path, non-interlaced PNG with 1-bit or 8-bit grayscale or 8-bit RGB, no `tRNS`, animation (`acTL`), or duplicate header; encoded file and decoded scanline payload are each limited to 64 MiB and at most `4096 × 4096` pixels. Grayscale 1/8-bit and RGB 8-bit are decoded; alpha is excluded because the accepted RGB subset has no alpha channel.
- **File settings:** `invert=false`, `useFrameExtension=false`, `uvTilingMode=0`, `alphaGain=1`, `alphaOffset=0`, `colorGain=(1, 1, 1)`, `colorOffset=(0, 0, 0)`; all must be neutral and not driven. `fileTextureName`, `colorSpace`, and `alphaIsLuminance` must not be driven.
- **Color spaces:** sRGB variants (`srgb`, `utility - srgb - texture`, `srgb encoded rec.709 (srgb)`) linearize each 8-bit value with the sRGB transfer curve (`x / 12.92` for `x <= 0.04045`, else `((x + 0.055) / 1.055)^2.4`); `raw`, `utility - raw`, `acescg`, and `scene-linear rec.709-srgb` are used as-is. No gamut conversion is performed.
- **Means:** pixels are averaged uniformly (not weighted by UV area); a grayscale mean is replicated to RGB. `scalar` is R for `outColor`, `outColorR`, and grayscale `outAlpha`, G for `outColorG`, and B for `outColorB`. `outAlpha` on RGB data is rejected.
- **Inverse candidate:** only a Raw-colorspace, single-channel grayscale `outColorR` yields `inverse = {file}.outTransparencyR`. Other color spaces or outputs return no inverse candidate.
- **Cache:** statistics are cached by `(path, srgb)` for one `convert_all` or one Builder batch via a context-local scope, never across operations, and only numeric means/channel counts are cached.

### Forward texture-metallic paths

If `metallic` is connected, statistics are read from that plug. If statistics are unavailable or have no numeric scalar mean, the approximation falls back to the conservative dielectric value `m = 0`, does not use an inverse transparency connection, and records WARN issues. A finite mean outside `[0, 1]` is clamped with a WARN issue.

**Verified direct texture path.** This path is used only when the metallic plug's statistics provide an `inverse` plug and `baseColorWeight` is a constant `1` (within `1e-4`). Then:

- `diffuseColor` and `specularFaceColor` both receive the base color (connected to the same base plug, or set to the same constant). If `baseColor` is missing, `diffuseColor` is left unchanged and the face falls back to constant `f0` with a WARN issue.
- `diffuseGain` connects to the verified inverse plug (`outTransparencyR`), so `1 − metallic` drives diffuse gain.
- The exponent is selected by the linear mean against `split`: mean `>= split` uses `metal_power`; mean `< split` uses `mixed_power`. With the current config, `0.8` selects `3.15` or `4.5`.
- A WARN issue reports all losses: the metallic plug used, inverse plug, mean, exponent and split; sharing the base color into the face instead of per-pixel `f0 × (1 − m) + C × m`; low-metalness areas over-reflecting base color; lost local metallic/face mixing; no color-space compensation; static statistics and configured exponents; and the need to review renders without modifying shared textures. An additional WARN issue is emitted when the mean is below `split`.

**Fallback constant-mean path.** It is used when the inverse plug is absent/unverified, when `baseColorWeight` is not a constant `1`, or when statistics are unreadable (unreadable uses `m = 0`). The mean metallic value is clamped and applied through the constant formulas above, with a WARN issue reporting the reason and the loss of spatial metallic variation, local reflection response, and live response to texture edits. A mean below `split` adds the low-metalness warning. `outTransparency` is never connected unless verified. No helper, arithmetic, pre-conversion, or color-space compensation node is created, and shared `file` nodes are not modified.

### Reverse inference from a metallic-model source

When the source config declares `metallic_model` and the target does not, conversion reads the source material without modifying it and attempts to recover `{metallic, baseColor, baseColorWeight}` overrides for ordinary transfer. If the target also declares `metallic_model`, these recovered values are then passed to forward approximation for the target. Inference is rejected with a WARN issue (`reverse inference rejected for {material}: ...`) and returns no overrides when any template or consistency check fails; an ordinary target then receives its ordinary mapped values (including base color and weight) and no inferred metallic value.

**Template checks.** `mode_attr`, `model_attr`, `energy_attr` must be unconnected constants matching `mode_value`, `model_value`, `energy_value` within `1e-4`; `edge` must be an unconnected constant white within `1e-4`; `exponent` must be an unconnected finite number. `baseColor` must be readable as a connection or constant RGB. Failures reject inference.

**Constant family.** Compute `m = (dielectric_power − p) / (dielectric_power − metal_power)` from the constant exponent `p`. It is valid only within the configured parameter family (`p` within the endpoints `±1e-4`, `m` in `[-5e-4, 1 + 5e-4]`; boundary values snap to `0` or `1`). Then cross-check:

- With constant `baseColor = C`: `specularFaceColor` must be unconnected and match `f0 × (1 − m) + C × m` within `2e-4`. For channels with `|C_i − f0| > 0.005`, independently inferred channel `m` values must have spread and mean within `5e-4` of `m`. If all channels are near `f0`, the face provides no independent metallic evidence; inference relies on the exponent and emits a WARN issue.
- With connected `baseColor`: for `m = 1` (within `1e-4`) the specular face must connect to the same source plug. For `m = 0` (within `1e-4`) an unconnected face must equal `(f0, f0, f0)`. For intermediate `m`, the face must be a constant matching `f0 × (1 − m) + mean(C) × m` using readable linearized texture statistics; missing statistics reject inference, and an intermediate-texture issue warns about low-metal over-reflection and lost local mixing. Any other face connection or mismatch rejects.
- `diffuseGain` must be a finite constant `dg >= -1e-4`. At `m = 1` (`1 − m <= 1e-4`), `dg` must be zero (`|dg| <= 1e-4`); recovered `B` is assumed `1` with a WARN issue that weight is unobservable. Otherwise recover `B = dg / (1 − m)`; negative `B` rejects, tiny negative values clamp to `0`, `|dg| <= 1e-4` records a zero-weight issue stating zero gain alone is not evidence of `m = 1`, and `1 − m <= 1e-2` records an ill-conditioned near-one warning.

Accepted constant-family inference returns `metallic = m`, the original `baseColor`, and `baseColorWeight = B`, with WARN issues noting that the constant parameter family matched, that a hand-built material matching the same formula is indistinguishable without history markers, and any warnings above.

**Direct texture family.** When source `baseColorWeight` is connected (the model's diffuse gain is connected to an inverse transparency plug), inference:

1. Takes the node from the weight connection and reads statistics for the canonical candidate `{node}.outColorR`.
2. Requires readable statistics whose `inverse` equals the exact `baseColorWeight` connection; unverified or unreadable candidates reject rather than recovering an arbitrary channel.
3. Clamps the scalar mean to `[0, 1]`, computes the expected exponent branch using `split`, and requires `exponent` to match within `1e-4`.
4. Requires the face topology to match a shared base color: if `baseColor` is connected, the face connection must equal it; if `baseColor` is constant, the face must be unconnected and close to that constant within `2e-4`.
5. Returns `metallic` as the canonical `{node}.outColorR` connection, the original `baseColor`, and `baseColorWeight = 1`.

WARN issues report the direct-family match and hand-built indistinguishability, that the original metallic output channel cannot be uniquely recovered from the inverse plug (G or alpha connections could have produced the same graph; canonical `outColorR` is assumed), and that the forward approximation losses still apply. The shared `file` node is never modified.

### Downgrade and refusal rules

- Metallic approximation is not exact conversion. Every forward approximation, fallback, loss, and rejected inference is a WARN issue; no silent exactness is claimed.
- No metallic helper nodes, pre-converted textures, mix/arithmetic nodes, or compensation nodes are created. Only target material attributes and connections to existing scene plugs are written.
- Stats limited to the verified static PNG subset cause either the verified inverse path or a reported fallback; unreadable metallic inputs use conservative `m = 0`; unsupported formats, animated/UDIM maps, adjusted or driven files, packed RGB, and unverified output channels are refused as inverse evidence.
- Reverse inference never guesses: template mismatch, non-constant mode/model/energy/edge/exponent, missing statistics, branch mismatch, wrong face topology, or unverified inverse plug each reject with a WARN issue. `m = 1` weight is unrecoverable and assumed `1`; zero gain with `m < 1` recovers `B = 0`; `C ≈ f0` loses independent evidence; near-one `B` is ill-conditioned.
- Textures and exponent parameters are static. Editing a texture requires reconverting to refresh fitted constants. Configured `split` and power values are empirical configuration parameters, not a universal physical calibration; measured support, deviations, and scope are documented in [Material verification](../verification/MATERIALS.md), not repeated here.

---

<a id="reflection-ior"></a>

## Reflection and IOR

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `specularWeight` | `specularWeight` | `specular` | `refl_weight` | `specular_weight` | `refl_weight` | `reflectionColorAmount` | `—` |
| `specularColor` | `specularColor` | `specularColor` | `refl_color` | `specular_color` | `refl_color` | `reflectionColor` | `—` |
| `specularRoughness` | `specularRoughness` | `specularRoughness` | `refl_roughness` | `specular_roughness` | `refl_roughness` | `reflectionGlossiness` * | `specularRoughness` |
| `specularAnisotropy` | `specularRoughnessAnisotropy` | `specularAnisotropy` | `refl_aniso` | `specular_roughness_anisotropy` | `refl_aniso` | `anisotropy` | `specularAnisotropy` |
| `ior` | `specularIOR` | `specularIOR` | `refl_ior` | `specular_ior` | `refl_ior` | `refractionIOR` | `specularIor` |

`*` The V-Ray glossiness attribute stores `1 - roughness` when `useRoughness = 0`; see [Roughness](#roughness) for conditional inversion and the target `useRoughness = 1` prerequisite.

`specularWeight` and `specularColor` have no target mapping on `PxrSurface`, so non-neutral source values are reported as omitted unless suppressed by the joint-model neutral rules (unconnected values equal to `1` or `(1, 1, 1)`). The PxrSurface specular face, edge, and exponent are owned by its configured `metallic_model`; when either side declares a model, those attributes are jointly handled as described in [Metallic](#metallic) instead of being copied from source specular controls.

`ior` is transferred as a generic scalar or connected value to each material's single mapped IOR attribute; no refractive-index conversion between renderer conventions is applied. `specularAnisotropy` is also transferred directly as a scalar or connection: there is no automatic sign conversion between unsigned and signed anisotropy conventions and no anisotropy rotation transfer. If writing a source value is rejected by the target attribute, it produces the normal non-critical write issue; sign/rotation compatibility caveats are recorded in [Compatibility](../guide/COMPATIBILITY.md).

---

<a id="roughness"></a>

## Roughness

`roughness` (diffuse roughness) and `specularRoughness` are separate universal attributes. All mapped roughness attributes share scalar/connection transfer rules; the special logic is glossiness-to-roughness inversion for renderers whose attribute stores glossiness in one mode.

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `roughness` | `baseDiffuseRoughness` | `diffuseRoughness` | `diffuse_roughness` | `base_diffuse_roughness` | `diffuse_roughness` | `roughnessAmount` | `diffuseRoughness` |
| `specularRoughness` | `specularRoughness` | `specularRoughness` | `refl_roughness` | `specular_roughness` | `refl_roughness` | `reflectionGlossiness` * | `specularRoughness` |

`*` Conditional inversion is declared by `VRayMtl` under `material.invert` for `specularRoughness`, `coatRoughness`, and `fuzzRoughness`, all gated by `useRoughness = 0`. `VRayMtl.roughness` (`roughnessAmount`) is a genuine roughness and is never inverted. Target `VRayMtl` sets `useRoughness = 1` as a material prerequisite so target roughness attributes hold roughness.

- **Inversion decision:** a source config `material.invert` entry may be `true` (always invert) or `{attribute, value}` (invert when the source material's toggle attribute equals `value`). An unmapped common attribute is ignored at DEBUG. Malformed specs are logged as WARN and skipped. If reading the source toggle fails, conversion logs WARN and conservatively assumes glossiness, enabling inversion. The source material is not modified.
- **Constant values:** compute `1 - x` directly and write it to the target.
- With V-Ray `useRoughness=0`, reflection, coat and sheen glossiness constants use `1 - x`. Each connected channel gets a `reverse` immediately before its target plug. Roughness mode passes through, and diffuse roughness is never inverted.The final scalar from the transferred texture, ramp or CC goes through `inputX` and `outputX`. The converter leaves `file.invert` unchanged and reports creation or wiring failures via WARN and `issues`.

---

<a id="transmission-opacity"></a>

## Transmission, Opacity and Thin-Walled

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `transmissionWeight` | `transmissionWeight` | `transmission` | `refr_weight` | `transmission_weight` | `refr_weight` | `refractionColorAmount` | `refractionGain` |
| `transmissionColor` | `transmissionColor` | `transmissionColor` | `refr_color` | `transmission_color` | `refr_color` | `refractionColor` | `refractionColor` |
| `opacity` | `geometryOpacity` | `opacity` | `opacity_color` | `geometry_opacity` | `opacity_color` | `opacityMap` | `presence` |
| `thinWalled` | `geometryThinWalled` | `thinWalled` | `refr_thin_walled` | `geometry_thin_walled` | `refr_thin_walled` | `refrThinWalled` | `thinGlass` |

Transmission weight and color follow the normal scalar/color rules; `transmissionColor` and `transmissionWeight` are a color/weight pair, so an unconnected black color with positive weight zeroes the weight. No additional physical glass model conversion is attempted beyond mapping these attributes. The joint metallic path emits an explicit WARN issue for a non-neutral or connected `transmissionWeight`, because reflection and refraction controls are not interchangeable on that model.

`opacity` is passed as a generic attribute: scalar values broadcast to `float3`/`double3` targets where needed, colors fall back to their first channel when the target is scalar, and existing connections migrate through `smart_connect`. Opacity is a cutout/RGB opacity control, not a universal alpha conversion; `PxrSurface` maps it to `presence`, and the joint metallic path emits an explicit WARN issue for non-neutral or connected values because cutout presence and RGB opacity can differ. `opacity` is excluded from the Alpha Is Luminance scan so genuine alpha textures are not altered. `thinWalled` transfers as a generic boolean/scalar attribute.

---

<a id="subsurface"></a>

## Subsurface Scattering

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `subsurfaceWeight` | `subsurfaceWeight` | `subsurface` | `ms_amount` | `subsurface_weight` | `ms_amount` | `translucencyAmount` | `subsurfaceGain` |
| `subsurfaceColor` | `subsurfaceColor` | `subsurfaceColor` | `ms_color0` | `subsurface_color` | `ms_color` | `translucencyColor` | `subsurfaceColor` |
| `subsurfaceRadius` | `subsurfaceRadius` | `subsurfaceRadius` | `ms_radius0` | `subsurface_radius` | `ms_radius` | `—` | `—` |
| `subsurfaceScale` | `subsurfaceRadiusScale` | `subsurfaceScale` | `ms_radius_scale` | `subsurface_radius_scale` | `ms_radius_scale` | `—` | `—` |

Color and weight transfer normally, including color/weight black zeroing and CC chains. When `subsurfaceWeight` is processed on target `VRayMtl`, the `translucencyMode = 6` (new SSS) prerequisite is applied; failure is critical. The config does not set `sssOn`, which is the legacy SSS switch and not a universal SSS enable.

`VRayMtl` and `PxrSurface` have no radius/scale mappings and declare the `subsurface` limitations listed in [Declared limitations](#weights). Conversion reports those lost controls when scattering is active or driven, and logs an informational note when inactive. From a source missing them, target defaults are used; no separate FastSSS material is created. The `builder_prerequisites` entry for `subsurfaceColor` on `VRayMtl` is Builder-only and does not affect conversion.

---

<a id="coat"></a>

## Coat

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `coatWeight` | `coatWeight` | `coat` | `coat_weight` | `coat_weight` | `coat_weight` | `coatColorAmount` | `—` |
| `coatColor` | `coatColor` | `coatColor` | `coat_color` | `coat_color` | `coat_color` | `coatColor` | `—` |
| `coatRoughness` | `coatRoughness` | `coatRoughness` | `coat_roughness` | `coat_roughness` | `coat_roughness` | `coatGlossiness` * | `clearcoatRoughness` |
| `coatIor` | `coatIOR` | `coatIOR` | `coat_ior` | `coat_ior` | `coat_ior` | `coatIor` | `—` |

`*` Conditional glossiness inversion applies under `VRayMtl.material.invert` (`useRoughness = 0`), as described in [Roughness](#roughness). Color/weight pairing is `coatColor/coatWeight`; black unconnected `coatColor` with positive weight zeroes the weight.

`PxrSurface` maps only `coatRoughness` to `clearcoatRoughness`. Its other coat controls are absent: non-neutral unmapped values are generally reported by the unmapped-source-value rule. On the joint metallic path, the neutral suppression rules can omit unconnected `coatColor`/`coatIor` values when source `coatWeight` is constant `0`, and a non-neutral or connected `coatWeight` also receives the explicit independent-coat-weight equivalence WARN issue. No coat data is synthesized for unmapped target controls.

---

<a id="fuzz"></a>

## Fuzz

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `fuzzWeight` | `fuzzWeight` | `sheen` | `sheen_weight` | `fuzz_weight` | `sheen_weight` | `sheenColorAmount` | `fuzzGain` |
| `fuzzColor` | `fuzzColor` | `sheenColor` | `sheen_color` | `fuzz_color` | `sheen_color` | `sheenColor` | `fuzzColor` |
| `fuzzRoughness` | `fuzzRoughness` | `sheenRoughness` | `sheen_roughness` | `fuzz_roughness` | `sheen_roughness` | `sheenGlossiness` * | `—` |

`*` `VRayMtl.sheenGlossiness` uses the same conditional `useRoughness = 0` inversion as other glossiness controls. `fuzzColor`/`fuzzWeight` is a color/weight pair; unconnected black color with positive weight zeroes the weight.

`PxrSurface` maps weight and color but not `fuzzRoughness`; its configured limitation (`Cone angle and roughness are not interchangeable.`) is active when `fuzzWeight` is connected, non-zero, or the lost roughness control is connected; otherwise it is an informational note once per batch. Other unmapped non-neutral fuzz values follow the generic omission warning.

---

<a id="emission"></a>

## Emission

| Universal attribute | aiOpenPBR | aiStd | RS Material | RS OpenPBR | RS StdMat | VRayMtl | PxrSurface |
|---|---|---|---|---|---|---|---|
| `emissionWeight` | `emissionLuminance` | `emission` | `emission_weight` | `emission_luminance` | `emission_weight` | `—` (folded) | `glowGain` |
| `emissionColor` | `emissionColor` | `emissionColor` | `emission_color` | `emission_color` | `emission_color` | `illumColor` | `glowColor` |

On `VRayMtl`, `material.fold_weight` declares `emissionColor`: `illumColor` is the folded emission color and there is no separate emission weight mapping. The two OpenPBR materials declare their native divisor `D` through `material.emission_scale`: `aiOpenPBRSurface` reads `defaultArnoldRenderOptions.nitsPerUnit` (default `1000` when the node is missing), `RedshiftOpenPBRMaterial` reads `redshiftOptions.enableUnits` (`683` on, `1000` off; default `683` when missing), and all other materials use fixed `1`. Conversion reads the current source and target scene values and computes `f = D_target / D_source`, applied once; different materials on the same renderer also convert. A missing node uses the validated default and records its source. An existing node whose query/read fails, attribute is missing, or value is invalid skips emission writes for that material and logs WARN plus a material `issues` entry instead of passing wrong values through. Conversion never initializes settings nodes or changes global units. Each batch lazily shares one settings snapshot, standalone conversions read fresh, and the snapshot is cleared on batch completion or exception (see [configuration reference](CONFIGURATION.md#material-emission-scale)).

- The four representation combinations follow [Weights, Values, and Channel Rules](#weights): independent to independent preserves color and scales static weights (dynamic weights keep connections and warn about the unapplied multiplier when `f ≠ 1`); independent to folded writes static `C × W × f`, zero weight outputs black, and a connected color passes exactly (including CC) only when its effective weight `W × f = 1`, otherwise the usable color is retained with per-material warnings for unfolded weight, unapplied multiplier, or lost driver; folded to independent copies color with target weight `0` for static black and `f` otherwise; folded to folded writes static `C × f`, keeps connected color, and warns about the unapplied multiplier when `f ≠ 1`. Intensity is never clamped to 1, shared upstream is not modified, and emission is not scaled twice.
- No `multiplyDivide` or other scaling/folding helper node is created. The three `PxrSurface → VRayMtl` weight-loss cases (connected color with static weight `0.5`, connected color with dynamic weight, and static color with dynamic weight) all retain the usable color and live connection and log WARN `issues`.
- Converting folded `VRayMtl` into an independent target copies the color and derives target weight; the original independent color/weight factors or a muted texture cannot be recovered from the folded color. Conversions where neither side declares folding, or both use the same representation, use ordinary mapping while still applying the emission multiplier `f`.
- `emissionColor/emissionWeight` is also a color/weight pair for black auto-zeroing where both are mapped; a texture or animation whose current frame is zero keeps its driver and is not zeroed. No fixed compensation is applied for reflection falloff, default specular, or saturation at very high inputs. No other emission attributes are part of the universal format.

---

<a id="normal-bump"></a>

## Normal and Bump

### Mapping and mode model

`normal_bump` is handled by the bump/normal converter before attribute transfer. Header aliases apply. A config segment is either a standalone node mapping or a material-attribute mapping (`is_material_attribute: true`).

| Config / renderer | Bump mapping | Normal mapping | Mode switch and values | Scale (bump / normal) | Input (bump / normal) | Output (bump / normal) | Texture source (bump / normal) |
|---|---|---|---|---|---|---|---|
| `maya` | `bump2d` | `bump2d` (shared type) | `bumpInterp`: `0` bump; `[1, 2]` normal (`1` tangent, `2` object) | `bumpDepth` / `bumpDepth` | `bumpValue` / `bumpValue` | `outNormal` / `outNormal` | `outAlpha` / `outColor` |
| `arnold` | `aiBump2d` | `aiNormalMap` (distinct types) | distinct type | `bumpHeight` / `strength` | `bumpMap` / `input` | `outValue` / `outValue` | `outAlpha` / `outColor` |
| `redshift` | `RedshiftBumpMap` | `RedshiftBumpMap` (shared type) | `inputType`: `0` bump; `[1, 2]` normal (`1` tangent, `2` object) | `scale` / `scale` | `input` / `input` | `out` / `out` | `outColor` / `outColor` |
| `vray` | material `bumpMap` | material `bumpMap` (embedded) | `bumpMapType`: `0` bump; `[1, 2]` normal (`1` tangent, `2` object) | `bumpMult` / `bumpMult` | `bumpMap` / `bumpMap` | material attribute, no node | `outColor` / `outColor` |
| `renderman` | `PxrBump` | `PxrNormalMap` (distinct types) | normal switch `orientation = 0`; no space map (tangent only) | `scale` / `bumpScale` | `inputBump` / `inputRGB` | `resultN` / `resultN` | `outAlpha` / `outColor` |

`normal_space` maps a switch value to `"tangent"` or `"object"` where the renderer supports both spaces (Maya, Redshift, V-Ray). Configs without a space switch support tangent only. Mappings that are material attributes write input, scale, and mode directly onto the target material; standalone mappings create a utility node. The loader merges the `common` defaults (`scale`, `file_source`, `default_scale`) into renderer sections where keys are missing.

### Collection and conversion

- Collection reads the source material through `BumpReader`, using configured node types from `config/bumpNormal.json` rather than assuming the source renderer's nodes. Node type selects the renderer mapping; for shared node types the mode switch determines bump versus normal, and both tangent and object mode values count as normal. A consumed input on a material attribute is ignored when its switch indicates the segment is not active.
- If the source or target renderer has no bump-normal config, or the target mode has no mapping, conversion logs SKIP and returns without an issue. If no source bump/normal data is found, it logs SKIP. A collected source with no usable input connection produces WARN issue `Bump/Normal conversion skipped: no input connection; check embedded texture paths` (except the empty embedded-path case below).
- Source and target renderers differ → create the target bump or normal node. Same renderer → reuse the existing source node: identify the connected source node, resolve its actual configured output attribute (including embedded-node `extra_nodes` outputs), and connect that output to the target material's `normal_bump` attribute. Same-renderer reuse does not copy the node.
- Standalone → standalone: create `{source_node}_{renderer_short_name}{Bump|Nrm}` with `cmds.shadingNode(..., asUtility=True)`; copy the source scale, connect the source input plug through the smart connection path to the target input, apply the target normal-space/mode switch, and connect the target output to the target material's configured `normal_bump` attribute. Creation, scale, mode, input, or output failures are critical and fail the material; the created node remains in the scene.
- Standalone → embedded: write the target material's configured input, scale, and mode directly; preserve the old source node.
- Embedded → standalone: read the source material's mapped input, scale, and mode; create and connect the target node. Embedded → embedded: write attributes on the target material.
- **Normal space preservation:** before conversion, an explicitly read `object` source space on a target mapping with no supported spaces logs a WARN issue that the object-space normal is not representable and the target default space is used. When the target mapping has an explicit mode switch, a declared `normal_space` table maps supported spaces to switch values; if the source space is explicitly known but the target table has no entry for it, conversion writes the effective mode value and logs a WARN issue `{node}: {space}-space normal not supported by this target; wrote mode {value!r}`. This also occurs for an explicit tangent source when the target switch has no `normal_space` table. Mappings without a mode switch, or conversions with no read source space (for example a distinct source node type), write no such switch warning.
- Naming uses the renderer-level `short_name` from `renderers.json` (fallback: renderer ID), not the material suffix.

### Embedded-path normal nodes

A normal mapping may declare `extra_nodes` entries with `path` for nodes whose texture path is stored inside the node instead of connected upstream. The current Redshift `RedshiftNormalMap` entry uses `path: tex0`, `output: outDisplacementVector`, `scale: scale` and inherits `file_source` from the normal mapping.

- Detection maps such a node directly to normal mode. If `tex0` is empty, it logs SKIP and creates no nodes.
- Materialization reuses an existing `file` node when possible: a `file` node whose name is `tex_{node}` (or that prefix plus digits), whose `fileTextureName` matches, and whose ownership tag `mcEmbeddedSource` matches the legacy source wins when its UV chain is complete; a tagged node with a broken UV chain is repaired. An untagged node is reused only when name, path, and complete UV chain all match. Here a complete UV chain means every connection in `P2D_CONNECTIONS` (`place2dTexture` transform/filter attributes plus `outUV -> uvCoord` and `outUvFilterSize -> uvFilterSize`) is fed by a `place2dTexture`.
- If no reusable file exists, it reuses a `place2dTexture` connected to the legacy node's `uvCoord`, otherwise creates `p2d_{legacy_node}`, then creates `tex_{legacy_node}` with `shadingNode("file", asTexture=True)`, tags it with string attribute `mcEmbeddedSource` (best-effort; tagging failure is a WARN and reuse falls back to name/path/UV matching), writes `fileTextureName`, and connects the complete `P2D_CONNECTIONS` set.
- Reading `path`, creating the file, writing `fileTextureName`, finding/creating the place2d node, or any place2d→file connection failure is critical: conversion fails as a bump/normal failure. Nodes created before the failure are kept. The batch-scoped file index (`reset_index()`) avoids duplicate materialization within one batch or standalone conversion.
- Transform attributes such as `repeats`, `wrap`, `uvSet`, `flipY`, and `unbiasedNormalMap` are not copied, and no color space is set on the materialized file. `RedshiftNormalMap` is tangent-space by convention.

---

<a id="displacement"></a>

## Displacement

Displacement is attached to shading engines, not materials. The main attribute loop skips `displacementScale` and `displacementTexture`; the displacement converter operates per shading engine using the enumerated source SG list. Cross-renderer conversion prepares all replacement nodes before any SG is touched and commits them inside the same shading-engine transaction as the surface wiring. Same-renderer conversion leaves SG displacement untouched.

| Material config | Configured node type | Texture input | Scale attribute | Output attribute | Vector inputs |
|---|---|---|---|---|---|
| `aiOpenPBRSurface`, `aiStandardSurface` | `displacementShader` | `displacement` | `scale` | `displacement` | — |
| `RedshiftMaterial`, `RedshiftOpenPBRMaterial`, `RedshiftStandardMaterial` | `RedshiftDisplacement` | `texMap` | `scale` | `out` | — |
| `VRayMtl` | `displacementShader` | `displacement` | `scale` | `displacement` | — |
| `PxrSurface` | `PxrDisplace` | `dispScalar` | `dispAmount` | `outColor` | `dispVector`, `modelDispVector` |

### Source collection

For each source SG, the source displacement slot is resolved from the source renderer's `displacement_slot` (fallback standard `displacementShader`). The first incoming connection (incoming-only query) names the source displacement node; it is parsed with the source material config's displacement input and scale attributes. Scale defaults to `1.0` when the attribute is absent; a read failure records a non-critical scale issue and keeps `1.0`. A configured vector input that exists and is connected or non-zero records a WARN issue that vector displacement is omitted and only scalar displacement is supported; a query failure for a vector input is critical. If the SG has no displacement node, conversion checks the source material's own configured displacement texture attribute: a nonexistent material attribute means no displacement, while an existing attribute query/read failure is critical; a connected texture is used with the material-level scale attribute (default `1.0`). A source node with no texture connection is skipped. Any source read failure is critical (`failed to read source displacement data`).

### Rules and target node creation

- If the target config has no `node_type` or no `displacementTexture` mapping, valid source displacements are reported as non-critical WARN issues (`valid source displacement was not converted`) and nothing is created.
- Both source and target configured with `displacementShader` are the native Maya displacement path: conversion is a no-op and leaves the native node on the SG. If a valid native source displacement is wired on a different slot than the target slot, a WARN issue reports that it remains on the source slot.
- When the target uses `displacementShader` and the source uses a real node type, current conversion creates a native `displacementShader` node (`cmds.shadingNode(..., asUtility=True)`), connects the copied texture to `displacement`, sets `scale`, and connects its `displacement` output to the target SG displacement slot. A target with a real node type creates that configured node type.
- For each SG, before node creation: inspect the target displacement slot; a read failure is critical (`refusing to overwrite an unknown network`). If the slot is already connected to a node other than the source displacement node, preparation fails critically with `refusing to overwrite ... connected to unrelated node ...`. The source texture's upstream history is also checked against foreign `native_patterns`: a matching native pattern skips that SG with WARN `native displacement pattern cannot be transferred safely`; history inspection failure is critical. These checks happen before any SG rewiring.
- A target node is named `{source_material}_{renderer_short_name}Disp`. SGs sharing the same source `(texture_plug, scale)` pair within one material reuse one target node; differing pairs get separate nodes.
- Texture connection uses `smart_connect` to the target input; failure is critical and aborts displacement preparation. Writing the target scale is non-critical: a failed scale write records a WARN issue and the node keeps its default strength. Target output selection tries the configured output attribute first, then `outDisplacement`, `out`, and `outColor`; no usable output is critical. Node creation failure is critical. Created nodes are kept even when preparation later fails.
- Preparation returns a `DisplacementPlan` (`entries` with `{sg, node, output}`, resolved `slots`, `source_slots`, `source_nodes`, `issues`, `critical`, `skipped`). If `plan.ok` is false, the material fails with reason `displacement conversion failed`, before any SG wiring changes.

### Commit, slot ownership, and cleanup

`apply(plan)` commits each prepared entry by connecting `{node}.{output}` to the target SG slot with `force=True` and records each applied `(sg, slot)` pair. If the old source displacement was on a different slot from the target slot and the source node is known, it queries the old slot's incoming connections, disconnects only plugs owned by that source node, and records those applied pairs. Query or disconnect failures are commit failures. When source and target share the same slot, the forced new connection replaces the old one; the old connection remains in the pre-commit snapshot for rollback because it was read before mutation. Old source displacement nodes are never deleted. Displacement commit failures participate in the surface transaction's rollback of touched slots.

---

<a id="texture-sharing"></a>

## Texture Sharing and Alpha Is Luminance

### Shared networks and source preservation

Attribute transfer does not copy bitmap textures. Connected source plugs are reused by the target material, so source and target share the same `file` and utility nodes; editing a shared texture affects every material using it. Embedded-path normal materialization is the only conversion step that creates `file` and `place2dTexture` nodes; metallic statistics only read existing files. Old source materials, bump/normal nodes, CC nodes, and displacement nodes stay in the scene; a new target material remains if a later stage fails.

Cross-renderer CC replacement is the one conversion operation that rewires an existing shared network: it redirects all downstream consumers of the source CC to the replacement and disconnects the old CC input. Unselected materials sharing that CC can therefore change appearance. Same-renderer conversion does not replace the chain. Save the scene first when CCs may be shared.

### Alpha Is Luminance policy and execution

Alpha Is Luminance is a non-critical post-commit fix. It runs only after `converted` is true (including a floating material with zero shading engines). Whether the target renderer runs it is controlled by `alpha_is_luminance` in `config/renderers.json` (default `true`; the shipped registry sets `false` for `redshift` and `renderman`, and leaves `arnold`/`vray` default `true`). When `false`, the scan is skipped before any query and only DEBUG is logged, without an issue. Independently, a cross-renderer conversion whose **source** config declares a non-empty `metallic_model` (strict dict) skips the fix at DEBUG so shared source textures consumed by metallic statistics are not modified; same-renderer conversion does not skip.

When executed:

1. Scan actual mapped target material attributes from the target config, deduplicating identical target plugs. Skip unmapped attributes and the universal attributes `opacity`, `displacementScale`, and `displacementTexture` (so genuine opacity/alpha and displacement textures are exempt). A plug that does not exist is skipped; a plug existence query failure records a non-critical issue.
2. From each existing target plug, recursively trace incoming plugs upstream to a maximum depth of 10, with a visited-node set, through intermediate nodes such as CC, ramp, layeredTexture, and bump nodes. An incoming `*.outAlpha` whose node exposes `fileTextureName` identifies the source `file` node. Traversal failures are logged as WARN; depth stops are DEBUG.
3. For each found file node, query `alphaIsLuminance`: if the attribute is absent, no write occurs; if already enabled, log DEBUG; if false, enable it with `setAttr` and log INFO for each newly enabled node. A query or write failure logs WARN and appends a non-critical issue `{common_attr}: alphaIsLuminance not enabled`; an exception escaping the whole fix is caught and reported as a WARN issue `alphaIsLuminance fix failed: ...`.
4. The fix never unlocks attributes or disconnects drivers. A locked attribute or incoming connection therefore fails to enable and is reported. Enabling a shared `file` node can affect other materials using its `outAlpha`; the converter still records the change. Each target plug is traced once even when several common attributes map to the same plug.

---

<a id="shading-engine"></a>

## Shading Engine Wiring

### Enumerating shading engines and resolving slots

Shading engines are enumerated from the source material's configured output attribute (`material.output`, default `outColor`) by querying connections of type `shadingEngine`; duplicate SG names are removed while preserving first-seen order. A query exception aborts before creating the target material and sets reason `failed to enumerate shading engines`. The number found is stored in `ConversionResult.total_sgs`.

`config/renderers.json` may declare distinct `surface_slot` and `displacement_slot` attribute names (defaults `surfaceShader` and `displacementShader`). The shipped RenderMan entry uses `rman__surface` and `rman__displacement`; other entries use the defaults. For each SG, a renderer's preferred slot is used when that plug exists on the SG, otherwise conversion falls back to the standard Maya slot and logs DEBUG. Invalid slot configuration also falls back to the standards. Snapshot, conflict detection, and rollback cover the source preferred slot, target preferred slot, both standard slots, and displacement slots per SG.

### Transactional commit order

1. Resolve the per-SG `slot_map` (`source_surface`, `target_surface`, `source_displacement`, `target_displacement`). If a displacement plan exists, its planned target slot is used.
2. **Snapshot before mutation.** Read the first incoming connection of every relevant slot on every target SG (`cmds.listConnections(..., source=True, destination=False, plugs=True)`). If any slot cannot be read, abort before rewiring: set `sg_failures` entries, `wired = 0`, `converted = false`, reason `failed to snapshot shading engine wiring`, and leave the scene unchanged. The created material remains and is reported as `unwired`.
3. **Refuse unrelated connections before mutation.** On each SG's target surface slot, an existing connection is allowed only when owned by `source_mat` or `new_mat`; otherwise append a conflict to `sg_failures`. For target displacement slots of SGs with prepared displacement, an existing connection is allowed only when owned by the source displacement node or the planned replacement node (the source owner is taken from the plan or the pre-commit source slot). Any conflict aborts with reason `refusing to overwrite unrelated shading engine connection`, `wired = 0`, `converted = false`, no SG changes, and the new material retained as `unwired`.
4. **Commit surfaces per SG.** Connect `{new_mat}.{material.output}` to the target surface slot with `force=True`; record the SG as wired and record `(sg, target_surface_slot)` as touched. Then, for every other snapshotted slot on that SG that has an original connection whose source node is exactly `source_mat`, disconnect it and record that `(sg, slot)` as touched. Connections owned by unrelated nodes, other renderers' slots, or other materials are never disconnected. Failures are appended per SG and processing continues to report further failures.
5. **Commit displacement if surfaces had no failures.** Apply the displacement plan as described under [Displacement](#displacement); collect any failures and all applied `(sg, slot)` pairs. If there were surface failures, displacement is not applied.
6. **Rollback on any commit failure.** Restore only the `(sg, slot)` pairs actually touched by this commit, using the snapshot captured in step 2. Set `sg_failures`, `wired_before_rollback` (count of SGs whose surface connection succeeded), `wired = 0`, `converted = false`, and reason `shading engine commit failed`. If restore is complete, `restored` is true; any restore error logs ERROR and makes it false. See [Transactions, Rollback and Undo](#transactions-undo).
7. **Success.** Set `converted = true` and `wired = len(wired_nodes)`. With no shading engines, conversion still succeeds with `wired = 0`, logs WARN `No shading engine connected`, and is not an unwired failure. Every SG is either wired or, on failure, rollback returns all touched slots to their pre-commit wiring; `partially_wired` remains a reserved result property and is not produced by the current atomic commit.

Unrelated target slot conflicts, unreadable snapshots, and commit failures are per-material failures and never overwrite or restore untouched slots. `sg_failures` items are dictionaries `{"sg": name, "reason": text}`.

---

<a id="transactions-undo"></a>

## Transactions, Rollback and Undo

### Per-material isolation and CC edge rollback

Each material gets a `ConversionResult`. Before material work, a CC edge transaction is opened. On success (`converted == true`), the CC transaction commits. On any failure or exception, it rolls back in reverse order:

- The original `old_src -> dst` connection is restored with a forced connection, replacing the replacement edge.
- Disconnected old CC inputs are reconnected.
- Source-to-target mappings added during this material are removed from the batch reuse cache, and generated target nodes are removed from the generated set; failed target CCs are never reused, though the nodes themselves remain in the scene.

Rollback failures are appended to `ConversionResult.rollback_failures`, logged as ERROR, make `restored = false`, and append `CC edge rollback failed` to `reason` when other reasons exist (or set it as the reason). If CC edge changes existed and were all restored with no SG failure, `restored` is set true. An exception inside conversion also triggers this rollback before being re-raised by `MaterialConverter.convert`; batch mode catches it into a failed result. Earlier successful materials in the same batch keep their committed CC conversions.

### Shading-engine rollback

The SG snapshot is the only restore source. Only slots recorded in `touched_slots` during this commit are restored. If the snapshot value was a connection, the original upstream plug is reconnected with `force=True`; if it was empty, every currently connected upstream plug on that slot is disconnected, leaving no connection. Restore failures log ERROR and set `restored = false`. `wired_before_rollback` preserves how many SG surface connections had succeeded before the failure; `wired` is always reported as `0`. CC edge rollback runs independently for the same failed material and can add its own failure details.

### Batch conversion and Undo

`MaterialConverter.convert_all(materials, target_node_type, on_progress=None)`:

- starts batch CC state (clearing prior reuse and per-material issue caches), resets the bump/normal file index, clears per-batch limitation-notice deduplication, opens one Maya Undo chunk (`cmds.undoInfo(openChunk=True)`) and uses a `texture_stats_scope` for batch-scoped stat caching;
- processes each material inside its own logger scope via `_convert_one_safe`: node-identification failure creates a skipped result, a source already equal to the target node type is skipped with SKIP, and an exception escaping `convert()` becomes a failed result with reason `conversion raised: ...`; other results are returned unchanged;
- invokes `on_progress(done, total, result)` after each material on the calling thread; an exception from the callback is logged as WARN and ignored;
- in `finally` clears in-batch state, batch CC state, and the bump file index, and closes the Undo chunk. Failure to open or close the chunk is logged as WARN and does not abort conversion.

All successful and failed scene changes from the batch belong to the one Undo chunk, so Ctrl+Z undoes the whole batch in one step (new materials and nodes, CC rewiring, and SG reconnect). Per-material rollback still leaves new target material/CC/disp nodes created before failure in the scene; they are simply not wired. A standalone `convert()` does not open an Undo chunk itself. The texture-statistics scope wraps `convert_all` (and Builder batch building) only; standalone conversions read statistics without cross-operation caching.

### Result model and classification

`ConversionResult` fields: `material`, `new_material`, `created`, `converted`, `wired`, `total_sgs`, `skipped`, `reason`, `issues`, `sg_failures`, `restored`, `wired_before_rollback`, `rollback_failures`. Properties:

- `unwired`: `total_sgs > 0 and wired == 0 and bool(sg_failures)`;
- `partially_wired`: `total_sgs > 0 and 0 < wired < total_sgs` (reserved; not reachable through atomic commit rollback);
- `has_issues`: non-empty `issues`.

`summarize_results()` returns `{"converted", "skipped", "failed", "unwired", "partial_wired", "with_issues"}`. Classification order: `skipped` counts skipped; otherwise `unwired` increments both `failed` and `unwired` (so it is a failure subclass counted before generic failure); otherwise `not (created and converted)` increments `failed`; otherwise `converted` increments and `with_issues` increments if issues are present. `partial_wired` is counted only for a converted partial result.

| Outcome | Result fields / classification |
|---|---|
| Full success without issues | `created=true`, `converted=true`, `wired=total_sgs`, not skipped; counted `converted` |
| Success with degradation | Same plus non-empty `issues`; counted `converted` and `with_issues` |
| Floating material (`total_sgs=0`) | `created=true`, `converted=true`, `wired=0`, no `sg_failures`; counted `converted`, WARN logged; Alpha Is Luminance still runs |
| Skipped | `skipped=true`, reason says already target or identification failure in batch; counted `skipped`, not failure |
| Failure before creation | `created=false`, `converted=false`, `reason` set; counted `failed`; no SG rollback |
| Failure after creation but before commit | `created=true`, `converted=false`, `reason` set; counted `failed`; CC edges roll back if changed; new nodes remain |
| Unwired snapshot/conflict/commit failure | `created=true`, `converted=false`, `total_sgs>0`, `wired=0`, non-empty `sg_failures`; counted `failed` and `unwired`; `restored` reports rollback; `wired_before_rollback` reports partial wiring when applicable |

---

<a id="warnings"></a>

## Warnings, Issues and Results

The shared `TransferOutcome` contract has `ok`, `issues`, `critical`, and `unsupported` (`bool(outcome) == ok`). Channel modules append non-critical degradation to `issues` and fatal failures to `critical`; `ConversionResult` promotes module issues into `result.issues` and a non-empty `critical` into material failure. Logging uses the structured logger with source, material, target, and node context; every caught exception is logged or reported, never silently swallowed.

### Critical failures

A critical failure sets `converted = false`, supplies a `reason`, prevents new SG wiring (or rolls it back), and rolls back CC edge changes made for that material. ERROR logs are written. Critical sources include:

- unknown source/target material types, failed attribute collection, failed source identification in direct conversion (batch reports identification failure as skipped), failed SG enumeration, target material creation failure, material or attribute prerequisite failure;
- bump/normal collection failure, failed node/attribute creation or critical wiring, scale/mode write failure, and critical embedded-path normal materialization;
- CC target mode configuration/selection, mode switch write/readback/verification, target CC node creation, outbound edge snapshot/redirect/disconnect failures, CC input query/read/write/verify/connection failures, `unsupported_mask`, `output_role_missing`, bypass input missing, and failed derived parameter group recovery (`recovery_failed`);
- displacement source read failure, target slot query/unrelated-owner conflict, foreign pattern history query failure, node creation failure, texture connection failure, and no usable output attribute;
- SG snapshot read failure, unrelated target slot conflict, surface or displacement commit failure, and failed rollback reporting.

### Non-critical issues and WARN

A non-critical issue appends to `result.issues`, logs WARN, and leaves `converted = true` when the SG commit succeeds; the material is counted as `with_issues`. Categories include:

- unmapped non-neutral source values (`no target mapping; source value omitted`), active declared limitations, and non-critical attribute failures (missing target plug, query/write failure, non-finite scalar, unsupported value type);
- skipped emission writes when the `emission_scale` setting is unreadable, missing, or invalid; unapplied static/dynamic weight, emission multiplier, or lost dynamic driver; failure to create or wire a glossiness reversal;
- foreign native `native_patterns` found in upstream history (`Native pattern ... may not evaluate in ...`) and unverified upstream pattern queries; valid source displacement left unconverted, vector displacement omissions, failed displacement scale read/write, native pattern displacement skips, native displacement left on a different slot, object-space normals on targets without space switches, and missing bump/normal input connections;
- CC source mode/unknown/read/driven issues, source parameter read/decode/guard/algorithm failures, ordinary target parameter write/readback/range failures, derived action protection and CC output bypass (`target_cc_missing`), and unsupported indirect/serial CC chains (left unconverted with target channel unwired);
- failed Alpha Is Luminance enablement or an exception in the fix.

### SKIP, DEBUG, and INFO

Known absence of work is logged at SKIP or DEBUG rather than turned into an issue: already-target material in batch, missing bump-normal config/mapping, no source bump/normal data, empty embedded normal path, no source displacement, no SG for displacement, no source mapping data, neutral CC parameters (DEBUG), and identical connections. Renderer `alpha_is_luminance=false` and the metallic cross-renderer guard log DEBUG without adding issues. Inactive limitation notices log INFO once per batch; emission settings snapshot source confirmation (scene value or validated default for a missing node) logs INFO once per snapshot; enabling Alpha Is Luminance and successful CC/SG/stage transitions log INFO; per-attribute successful values generally log DEBUG.

### Deduplication and caching

CC issues are deduplicated within one material by `(source CC node, target renderer, parameter or switch, reason code)`. `begin_material()` clears per-material issue storage, source entries, and transaction state while preserving batch CC reuse; `begin_batch`/`end_batch` (and `reset`) clear reuse and issue caches. Failed target CCs are not added to the batch reuse cache. Limitation informational notes are deduplicated per batch; active material issues are recorded per material. Emission scene settings are read lazily, shared once per batch (each setting read once), and reread for standalone conversions; the snapshot is cleared when a batch/conversion finishes or raises, and setting errors are recorded per material as issues rather than hiding other materials behind a batch-wide cached error. Batch texture statistics cache is keyed by `(path, srgb)` and cleared at scope exit. Batch summary logs WARN counts for `unwired`, `partial_wired`, `with_issues`, `failed`, and rolled-back partial SG wiring. Measured validation conditions, errors, and scope are maintained in [Material verification](../verification/MATERIALS.md) and the color-correction reference; they are not part of converter behavior.

---

<a id="related-documents"></a>

## Related Documents

| Topic | English | 简体中文 |
|---|---|---|
| Project home | [README.md](../../README.md) | [docs/README_zh.md](../README_zh.md) |
| Configuration and validation | [CONFIGURATION.md](CONFIGURATION.md) | [CONFIGURATION_zh.md](CONFIGURATION_zh.md) |
| Color correction conversion | [COLOR_CORRECTION.md](COLOR_CORRECTION.md) | [COLOR_CORRECTION_zh.md](COLOR_CORRECTION_zh.md) |
| Compatibility and known limitations | [COMPATIBILITY.md](../guide/COMPATIBILITY.md) | [COMPATIBILITY_zh.md](../guide/COMPATIBILITY_zh.md) |
| Material verification | [MATERIALS.md](../verification/MATERIALS.md) | [MATERIALS_zh.md](../verification/MATERIALS_zh.md) |
| This document | [CONVERSION.md](CONVERSION.md) | [CONVERSION_zh.md](CONVERSION_zh.md) |
