# Known limitations and conversion losses

[Home](../README.md) · [简体中文](KNOWN_LIMITATIONS_zh.md) · [Full compatibility tables](guide/COMPATIBILITY.md)

> [!WARNING]
> **Save your scene before converting between renderers.** If two materials share a color correction (CC) node, converting one also redirects the other to the replacement CC. Selecting only one material does not isolate it. Separate shared networks first if you need independent control.

Choose the **source material**, then find the **target** in its table. Arrows are one-way. Only known risks are listed; unlisted directions still need a test render. This page is based on the repository's material/CC/bump configurations, the conversion code, and existing tests and verification documents. No render was re-executed; configuration support does not mean arbitrary networks or pixel equivalence.

**Warning legend**

- **Yes**: when triggered, each material logs WARN and records a material `issue`; the material still reports `converted=True`, is counted as `with_issues` in the batch, and the batch summary logs WARN.
- **Batch INFO**: an inactive declared limitation logs INFO only and is not added to `issues`; the same message text is logged once per batch, or on every standalone conversion.
- **Partial**: only some detectable steps warn; review the rest manually.
- **No**: no automatic warning; inspect manually.
- **Critical failure**: logs ERROR, sets `converted=False`, skips shading-engine wiring and rolls back the material's CC edges; newly created nodes remain in the scene.
- **Declared limitation activation**: active when the source `active_when` weight has a connection, non-zero value or is unreadable, or any lost control has a connection; inactive logs batch INFO only. This applies to both SSS and Fuzz limitations.

**Loss types**

- **Definite loss**: the target cannot express the source value or connection (skipped, default used, blacked out, disconnected, etc.).
- **Approximation**: the converter writes a formula, statistic or inferred value; appearance is not guaranteed and a test render is required.
- **Conditionally preserved**: preserved exactly when the trigger is met; otherwise degraded or warned as described in the row.
- **Manual check**: not converted, only noted, or not warned; inspect or rebuild in the target material or upstream network.

**Source materials:** [aiStandardSurface](#aistandardsurface) · [aiOpenPBRSurface](#aiopenpbrsurface) · [RedshiftMaterial](#redshiftmaterial) · [RedshiftStandardMaterial](#redshiftstandardmaterial) · [RedshiftOpenPBRMaterial](#redshiftopenpbrmaterial) · [VRayMtl](#vraymtl) · [PxrSurface](#pxrsurface)

**Source CC nodes:** [aiColorCorrect](#aicolorcorrect) · [RedshiftColorCorrection](#redshiftcolorcorrection) · [VRayColorCorrection](#vraycolorcorrection) · [PxrColorCorrect](#pxrcolorcorrect) · [colorCorrect](#colorcorrect)

[Channel coverage](#channels) · [Subsurface scattering (SSS)](#sss) · [Emission](#emission-details) · [Normals and bump](#normals) · [Displacement](#displacement) · [General limits](#general)

## 1. Material conversion

Emission scale is the target divisor divided by the source divisor. Arnold OpenPBR defaults to 1000; Redshift OpenPBR uses 683 with units on and 1000 with units off; other materials use 1. A missing settings node uses the validated default. If an existing settings node cannot be read, its attribute is missing or its value is invalid, emission transfer for that material is skipped with WARN and `issues`.

<a id="channels"></a>
### Channel coverage and unsupported features

The table summarizes every channel in `config/material/common.json`, so you can first see what converts and what needs manual work. Per-direction triggers are in the material tables and dedicated sections below.

| Channel | Coverage | Main limits and warnings | Details |
|---|---|---|---|
| Base/diffuse (`baseColor`, `baseColorWeight`, `roughness`) | Direct mapping on all 7 materials | When the source color is static pure black and its weight is static > 0, the source weight is treated as 0 (INFO only, no warning); `PxrSurface` base color/weight are handled by the metallic joint model | Metalness and reflections, General limits |
| Specular (`specularWeight`, `specularColor`, `specularRoughness`, `specularAnisotropy`, `ior`) | Direct mapping except `PxrSurface` lacks `specularWeight`/`specularColor` | Into `PxrSurface`, non-neutral/connected values log `no target mapping` WARN (static `specularWeight=1`, `specularColor=(1,1,1)` excepted); **out of `PxrSurface`, target defaults are used with no warning**; V-Ray source `useRoughness=0` conditionally inverts `specularRoughness`; negative anisotropy written to an unsigned target fails with WARN; `rotation` is not converted and has no warning; IOR is copied directly with no physical refraction conversion | Material tables, General limits |
| Metalness (`metallic`) | Direct mapping on 6 materials; `PxrSurface` has no direct property and uses joint-model approximation/inference | Into `PxrSurface`: constant/texture metalness approximation warns per material; out of `PxrSurface`: template/value/texture checks reject and skip inference, while success still warns about degeneracy or non-unique recovery; `RedshiftMaterial` metallic prerequisite failure is critical | Metalness and reflections |
| Transmission/refraction (`transmissionWeight`, `transmissionColor`, `thinWalled`) | Mapped on all 7 materials | No physical glass-model conversion; the joint path involving `PxrSurface` adds WARN for non-neutral/connected `transmissionWeight` (glass reflection and refraction controls are not equivalent); `thinWalled` is a thin-wall switch, **not Thin Film** | Material tables, Thin Film row |
| Subsurface scattering (`subsurfaceWeight`, `subsurfaceColor`, `subsurfaceRadius`, `subsurfaceScale`) | Complete on 5 materials; `VRayMtl` lacks radius/scale, `PxrSurface` lacks MFP/radius/scale | See [Subsurface scattering (SSS)](#sss); V-Ray target `translucencyMode=6` prerequisite failure is critical; V-Ray Legacy SSS is not migrated and has no warning; `PxrSurface` and `VRayMtl` both lack radius/scale, so there is no limitation notice at all | SSS section |
| Coat (`coatWeight`, `coatColor`, `coatRoughness`, `coatIor`) | `PxrSurface` maps only `coatRoughness→clearcoatRoughness`; complete on the other 6 materials | Into `PxrSurface`, other coat controls log `no target mapping` WARN when non-neutral/connected (`coatColor`/`coatIor` excepted when `coatWeight` is unconnected 0); **out of `PxrSurface`, target defaults are used with no warning**; V-Ray source `useRoughness=0` conditionally inverts `coatRoughness` | Material tables, General limits |
| Fuzz/sheen (`fuzzWeight`, `fuzzColor`, `fuzzRoughness`) | Mapped except `PxrSurface` lacks `fuzzRoughness` | `PxrSurface` declared limitation `Cone angle and roughness are not interchangeable.`: active warns per material, inactive logs batch INFO; V-Ray source `useRoughness=0` conditionally inverts `fuzzRoughness` | Material tables, General limits |
| Emission (`emissionWeight`, `emissionColor`) | All representable; `VRayMtl` stores folded color `illumColor` with no independent weight | OpenPBR divisors 1000/683/1000 only scale constants; dynamic weights that cannot be scaled keep their connection and WARN; `RedshiftMaterial` target weight connections may be ignored by the renderer; V-Ray folding and `PxrSurface→VRayMtl` degrade as tabulated | Emission |
| Opacity (`opacity`) | Mapped on all 7 materials (`PxrSurface→presence`) | Joint path adds WARN for non-neutral/connected `opacity` (cutout `presence` and RGB opacity may differ); color written to a scalar target falls back to the first channel with INFO only; excluded from Alpha Is Luminance scanning | Material tables, General limits |
| Thin Film (thin-film interference/iridescence) | **Out of scope**: no Thin Film mapping in generic attributes or any material JSON | Not collected, converted or warned; Thin Film switch, thickness, IOR, absorption, etc. in the source material must be rebuilt manually in the target. Different from the supported `thinWalled` (thin wall) | — |
| Normal/bump (`normal_bump`) | Mapped on all 7 materials, standalone nodes or V-Ray material attributes | Same renderer reuses the existing node; object-space normals converted to Arnold/RenderMan fall back to tangent with WARN; legacy `RedshiftNormalMap` preserves the path only and does not copy texture settings | Normals and bump |
| Displacement (`displacementScale`, `displacementTexture`) | Configured on all 7 materials (Arnold/V-Ray native `displacementShader`, Redshift real nodes, RenderMan `PxrDisplace`) | Same renderer leaves displacement untouched; RenderMan native displacement patterns are skipped with WARN; vector displacement is omitted with WARN; a failed Scale write only warns and keeps the default | Displacement |
| Color correction (CC) | 5 CC node configurations; cross-renderer replacement in place, same-renderer reuse | Skipped parameters warn individually; critical target-mode/input/role/mask failures abort the material; shared CC replacement affects unselected materials | Color correction nodes |
| Other native properties | Source properties not listed in `common.json` are not collected | Includes Thin Film, `PxrSurface` MFP/unmapped controls, V-Ray Legacy SSS, anisotropy `rotation`, unconfigured Maya `colorCorrect` parameters, other renderers' procedural textures/utility nodes, etc.; usually no warning, inspect manually. Configured exceptions (limitations, joint model, native patterns, etc.) warn as described in their sections | General limits |

<a id="sss"></a>
### Subsurface scattering (SSS)

| Common attribute | `aiOpenPBRSurface` | `aiStandardSurface` | `RedshiftMaterial` | `RedshiftOpenPBRMaterial` | `RedshiftStandardMaterial` | `VRayMtl` | `PxrSurface` |
|---|---|---|---|---|---|---|---|
| `subsurfaceWeight` | `subsurfaceWeight` | `subsurface` | `ms_amount` | `subsurface_weight` | `ms_amount` | `translucencyAmount` | `subsurfaceGain` |
| `subsurfaceColor` | `subsurfaceColor` | `subsurfaceColor` | `ms_color0` | `subsurface_color` | `ms_color` | `translucencyColor` | `subsurfaceColor` |
| `subsurfaceRadius` | `subsurfaceRadius` | `subsurfaceRadius` | `ms_radius0` | `subsurface_radius` | `ms_radius` | — | — |
| `subsurfaceScale` | `subsurfaceRadiusScale` | `subsurfaceScale` | `ms_radius_scale` | `subsurface_radius_scale` | `ms_radius_scale` | — | — |

- **Direct mapping.** Weight and color transfer as ordinary scalar/color attributes and a color/weight pair across all 7 materials (a static pure-black color with a positive weight zeros the weight with INFO). `aiStandardSurface`, `aiOpenPBRSurface` and the 3 Redshift materials have complete weight, color, radius and scale mappings; converting among them transfers SSS directly with no SSS limitation notice.
- **V-Ray modes.**
  - Target `VRayMtl`: maps only `translucencyAmount` (weight) and `translucencyColor` (color). When `subsurfaceWeight` is processed, it writes the `translucencyMode=6` (new SSS) prerequisite; a failed write is critical and aborts the material. Conversion never sets `sssOn` (Legacy SSS switch) and never creates a FastSSS material.
  - Source `VRayMtl`: reads only `translucencyAmount` and `translucencyColor`; it does not inspect `translucencyMode` or `sssOn`. If the source material uses Legacy SSS (`sssOn` and old parameters), those parameters are not migrated and there is no dedicated warning; switch the source to new SSS parameters first or rebuild manually.
  - `VRayMtl` declares the `subsurface` limitation message `Limited SSS support. Review scattering settings.` and does not map `subsurfaceRadius`/`subsurfaceScale`.
- **PxrSurface and MFP.** `PxrSurface` maps only `subsurfaceGain` (weight) and `subsurfaceColor` (color); it has no mean free path (MFP), radius or scale mapping. Its declared limitation message is `Review mean free path and scene units.` Converting into `PxrSurface` drops source radius/scale and uses target defaults; converting out of `PxrSurface` uses target defaults for radius/scale. MFP and scene units must be reviewed manually.
- **Missing on both sides.** Both directions of `PxrSurface ↔ VRayMtl` lack `subsurfaceRadius` and `subsurfaceScale`. A limitation notice is generated only when the limited side lacks a mapping that the other side has, so SSS radius/scale in these two directions produce **no limitation notice, WARN or INFO**; both sides use their own defaults and require manual review. Weight and color still transfer as ordinary attributes.
- **Per-direction limitation notices and warning conditions.**

| Direction | Missing side and notice text | Active when | When active | When inactive |
|---|---|---|---|---|
| `aiStandardSurface` / `aiOpenPBRSurface` / `RedshiftMaterial` / `RedshiftOpenPBRMaterial` / `RedshiftStandardMaterial` → `VRayMtl` | Target lacks `subsurfaceRadius`, `subsurfaceScale`: `cannot be transferred to the target. Limited SSS support. Review scattering settings.` | Source SSS weight attribute has a connection, non-zero value or is unreadable; or source `subsurfaceRadius`/`subsurfaceScale` has a connection | Per-material WARN (code `channel_limit`) plus `issues`; target keeps default scattering settings | INFO only, not in `issues`; same message once per batch, every standalone conversion |
| `VRayMtl` → the 5 materials above | Source lacks `subsurfaceRadius`, `subsurfaceScale`: `missing on source, so target defaults will be used. Limited SSS support. Review scattering settings.` | Source `translucencyAmount` has a connection, non-zero value or is unreadable (source has no radius/scale mapping, so their connections cannot be detected) | Per-material WARN plus `issues`; target uses default radius/scale | INFO only (deduplicated per batch) |
| The 5 materials above → `PxrSurface` | Target lacks `subsurfaceRadius`, `subsurfaceScale`: `cannot be transferred to the target. Review mean free path and scene units.` | Source SSS weight has a connection, non-zero value or is unreadable; or either source radius/scale has a connection | Per-material WARN plus `issues`; target uses defaults | INFO only (deduplicated per batch) |
| `PxrSurface` → the 5 materials above | Source lacks `subsurfaceRadius`, `subsurfaceScale`: `missing on source, so target defaults will be used. Review mean free path and scene units.` | Source `subsurfaceGain` has a connection, non-zero value or is unreadable (source has no radius/scale mapping) | Per-material WARN plus `issues`; target uses default radius/scale | INFO only (deduplicated per batch) |
| `PxrSurface` ↔ `VRayMtl` | Both sides lack radius/scale | Not applicable | No warning, no INFO | No notice; inspect manually |

- **Important boundary:** if SSS weight is static 0 with no connection, and source radius/scale (where mapped) also have no connections, the limitation is inactive—even when radius/scale are static non-default constants, only INFO is logged once per batch and no per-material WARN is emitted. When targeting `VRayMtl` and `subsurfaceWeight` data exists, the `translucencyMode=6` prerequisite still runs; failure aborts the material.

<a id="emission-details"></a>
### Emission

`emission_scale` declares the native divisor `D` needed for one unit of linear emission intensity. For independent weight materials `E = C × W / D`; for folded materials `E = C / D`; the conversion factor `f = D_target / D_source` is applied once. Current declarations: `aiOpenPBRSurface` reads `defaultArnoldRenderOptions.nitsPerUnit` (`aiOptions`, default 1000 when the node is missing); `RedshiftOpenPBRMaterial` selects 683 when `redshiftOptions.enableUnits` is on and 1000 when off (default 683 when missing); other materials are fixed at 1. If a settings node cannot be read, its attribute is missing or its value is invalid, the material's emission color and weight writes are skipped with WARN and `issues`, never passed through as a wrong value.

| Source form | Target form | Behavior and loss | Warning condition |
|---|---|---|---|
| Independent color + weight | Independent color + weight | Color preserved; static weight writes `W × f` (unclamped); dynamic weight keeps its connection | Weight connected and `f ≠ 1` logs per-material WARN that the scale was not applied |
| Independent color + weight | Folded color (`VRayMtl`) | Static color and static weight write `C × W × f`; static weight 0 sets black (even with a connected color) with no warning; connected color with effective weight `W × f = 1` passes through exactly (including CC); otherwise the available color is retained | Connected color with `W × f ≠ 1` warns weight not folded or scale not applied; connected weight warns dynamic driver lost (`f ≠ 1` adds a scale warning); missing/invalid/non-finite weight sets black and warns |
| Folded color (`VRayMtl`) | Independent color + weight | Color transfers as-is; static pure black sets target weight 0, other constants or connected color set target weight `f` (1 for non-emission pairs) | No warning; original independent color/weight factors and muted textures cannot be recovered; effective emission is preserved for the current color |
| Folded color | Folded color | Constant writes `C × f`; connected color keeps its connection | Connected color with `f ≠ 1` warns scale not applied (`VRayMtl` to itself only, skipped in batches) |

- **No helper nodes.** Apart from the target material and real replacement nodes, the converter creates no `multiplyDivide` or compensation node for emission; constants are computed directly, dynamic inputs keep their connections and warn per material.
- **RedshiftMaterial target weight connection.** When the source emission weight is connected and successfully wired to `RedshiftMaterial.emission_weight`, a WARN notes that Redshift may ignore the shader input at render time; constant weights or color-only connections do not trigger it. Render tests confirmed ignored weight textures, but the warning alone does not prove that animation fails; test areas with different weights.
- **PxrSurface → VRayMtl.** `PxrSurface` controls emission with `glowColor × glowGain`; the corresponding `VRayMtl` input is `illumColor` alone. The converter multiplies constants directly and does not insert multiplication nodes after textures.

| `glowColor` | `glowGain` | Target result | Loss type | Weight loss warning |
|---|---|---|---|---|
| Constant | Constant (including 0) | Product written (black when weight is 0) | Conditionally preserved | No |
| Texture | 0 | Target set to black; texture not retained | Definite loss (zero emission is correct, but the texture connection is lost) | No |
| Texture | 1 | Texture connected directly | Conditionally preserved | No |
| Texture | 0.5 | Texture retained; pure emission about twice as bright as expected | Approximation/manual check | Yes |
| Texture | 2 | Texture retained; pure emission about half as bright as expected | Approximation/manual check | Yes |
| Constant or texture | Texture or animation driver | Available color retained; emission no longer follows the weight | Definite loss of dynamic weight | Yes |

Independent-weight emission from `aiStandardSurface`, `aiOpenPBRSurface` and the Redshift materials converted to `VRayMtl` follows the same folding rules; `aiOpenPBRSurface`/`RedshiftOpenPBRMaterial` also warn about unapplied scale when `f ≠ 1`. A connected color with `W × f = 1` passes through exactly; for example, with `aiOpenPBRSurface → VRayMtl` at the default Arnold divisor 1000, only static weight 1000 passes through exactly, while weight 1 retains the color and warns that the scale was not applied. Converting back recovers only the combined color and a weight derived from the target divisor; the original independent weight, original color or muted texture cannot be reconstructed. Adjust the texture output or rebuild animation on the target branch only, leaving shared textures untouched.

<a id="aistandardsurface"></a>
### Arnold / aiStandardSurface

All attributes map directly. For the same-renderer target `aiOpenPBRSurface`, the existing bump/normal and CC chains are reused and displacement is not converted.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Emission (`emission`) | Connected weight and scale ≠ 1 (OpenPBR default divisor 1000, this material 1) | Conditionally preserved: driver kept, scale not applied | Yes |
| → `PxrSurface` | Metallic (`metalness`) | Constant or texture metalness present (including 0) | Approximation: joint model writes reflection parameters; approximation/statistics/degeneracy losses warn individually; CC-driven metallic/weight is not approximated and warns | Yes |
| → `PxrSurface` | Specular Weight/Color, Coat Weight/Color/IOR | Source value non-neutral or connected (`specularWeight=1`, `specularColor=(1,1,1)`, and `coatColor`/`coatIor` with static `coatWeight=0` excepted) | Definite loss: no target mapping, defaults used | Yes |
| → `PxrSurface` | Subsurface Radius/Scale | No target mapping; active when source SSS weight is connected/non-zero or source radius/scale is connected | Definite loss: target defaults; active per-material WARN, inactive batch INFO (see SSS) | Yes / Batch INFO |
| → `PxrSurface` | Fuzz Roughness (`sheenRoughness`) | No target mapping; source fuzz weight connected/non-zero or `sheenRoughness` connected | Definite loss: target default; active per-material WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight (joint path) | Source value non-neutral or connected (`opacity≠1`, `transmissionWeight≠0`, `coatWeight≠0`) | Approximation/manual check: extra warning that presence vs RGB opacity, glass reflection/refraction, and independent coat weight are not equivalent; non-zero `coatWeight` also gets a missing-mapping WARN | Yes |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | Source weight connected and wired successfully | Manual check: Redshift may ignore the shader input (constant weights do not trigger) | Yes |
| → `RedshiftOpenPBRMaterial` | Emission (`emission`) | Connected weight and f=683 (units on) or 1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `VRayMtl` | Emission (`emission` → `illumColor`) | Connected color with effective weight `W×f ≠ 1` (f=1), or connected weight | Conditionally preserved/definite loss: available color retained; weight not folded, scale not applied or dynamic driver lost; static constants multiply directly, static weight 0 sets black without warning | Yes (when triggered) |
| → `VRayMtl` | Subsurface Radius/Scale | Target lacks radius/scale; source weight connected/non-zero or source radius/scale connected | Definite loss: target default scattering settings; active per-material WARN, inactive batch INFO (see SSS) | Yes / Batch INFO |

Unlisted targets map attributes directly with no attribute loss listed here; still inspect normals, displacement, CC and general limits.

<a id="aiopenpbrsurface"></a>
### Arnold / aiOpenPBRSurface

All attributes map directly. For the same-renderer target `aiStandardSurface`, the existing bump/normal and CC chains are reused and displacement is not converted.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiStandardSurface` | Emission Luminance (`emissionLuminance`) | Connected weight and scale ≠ 1 (f=0.001) | Conditionally preserved: driver kept, scale not applied | Yes |
| → `PxrSurface` | Emission Luminance (`emissionLuminance`) | Connected weight and scale ≠ 1 (f=0.001) | Conditionally preserved: driver kept, scale not applied | Yes |
| → `PxrSurface` | Metallic (`baseMetalness`) | Constant or texture metalness present (including 0) | Approximation: joint model writes reflection parameters; warns individually; CC-driven metallic/weight is not approximated and warns | Yes |
| → `PxrSurface` | Specular Weight/Color, Coat Weight/Color/IOR | Source value non-neutral or connected (neutral exceptions as above) | Definite loss: no target mapping, defaults used | Yes |
| → `PxrSurface` | Subsurface Radius/Scale | No target mapping; active conditions as in SSS | Definite loss: target defaults; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Fuzz Roughness (`fuzzRoughness`) | No target mapping; source fuzz weight connected/non-zero or `fuzzRoughness` connected | Definite loss: target default; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight (joint path) | Source value non-neutral or connected | Approximation/manual check: extra non-equivalence warning; non-zero `coatWeight` also gets a missing-mapping WARN | Yes |
| → `RedshiftMaterial` | Emission Luminance (`emissionLuminance`) | Connected weight and f=0.001 ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | Source weight connected and wired successfully | Manual check: Redshift may ignore the shader input | Yes |
| → `RedshiftOpenPBRMaterial` | Emission Luminance (`emissionLuminance`) | Connected weight and f=0.683 (units on) or 1 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `RedshiftStandardMaterial` | Emission Luminance (`emissionLuminance`) | Connected weight and f=0.001 ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `VRayMtl` | Emission Luminance (`emissionLuminance` → `illumColor`) | Connected color with effective weight `W×f ≠ 1` (f=0.001), or connected weight | Conditionally preserved/definite loss: available color retained; weight/scale/dynamic driver loss; static weight 0 sets black without warning; at default divisor 1000 static weight 1000 passes through exactly | Yes (when triggered) |
| → `VRayMtl` | Subsurface Radius/Scale | Target lacks radius/scale; active conditions as in SSS | Definite loss: target default scattering settings; active WARN, inactive batch INFO | Yes / Batch INFO |

<a id="redshiftmaterial"></a>
### Redshift / RedshiftMaterial

All attributes map directly. Converting among `RedshiftOpenPBRMaterial` and `RedshiftStandardMaterial` on the same renderer reuses existing bump/normal and CC chains and does not convert displacement; apart from emission scale/connection notes, attributes transfer directly.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Emission Weight (`emission_weight`) | Connected weight and f=1000 ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `PxrSurface` | Metallic (`refl_metalness`) | Constant or texture metalness present (including 0) | Approximation: joint model writes reflection parameters; warns individually; CC-driven metallic/weight is not approximated and warns | Yes |
| → `PxrSurface` | Specular Weight/Color, Coat Weight/Color/IOR | Source value non-neutral or connected (neutral exceptions as above) | Definite loss: no target mapping, defaults used | Yes |
| → `PxrSurface` | Subsurface Radius/Scale | No target mapping; active conditions as in SSS | Definite loss: target defaults; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Fuzz Roughness (`sheen_roughness`) | No target mapping; source fuzz weight connected/non-zero or `sheen_roughness` connected | Definite loss: target default; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight (joint path) | Source value non-neutral or connected | Approximation/manual check: extra non-equivalence warning; non-zero `coatWeight` also gets a missing-mapping WARN | Yes |
| → `RedshiftOpenPBRMaterial` | Emission Weight (`emission_weight`) | Connected weight and f=683 (units on) or 1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `VRayMtl` | Emission Weight (`emission_weight` → `illumColor`) | Connected color with effective weight `W×f ≠ 1` (f=1), or connected weight | Conditionally preserved/definite loss: available color retained; weight not folded or dynamic driver lost; static weight 0 sets black without warning | Yes (when triggered) |
| → `VRayMtl` | Subsurface Radius/Scale | Target lacks radius/scale; active conditions as in SSS | Definite loss: target default scattering settings; active WARN, inactive batch INFO | Yes / Batch INFO |

<a id="redshiftstandardmaterial"></a>
### Redshift / RedshiftStandardMaterial

All attributes map directly. Same-renderer targets (`RedshiftMaterial`, `RedshiftOpenPBRMaterial`) reuse existing bump/normal and CC chains and do not convert displacement.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Emission Weight (`emission_weight`) | Connected weight and f=1000 ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `PxrSurface` | Metallic (`metalness`) | Constant or texture metalness present (including 0) | Approximation: joint model writes reflection parameters; warns individually; CC-driven metallic/weight is not approximated and warns | Yes |
| → `PxrSurface` | Specular Weight/Color, Coat Weight/Color/IOR | Source value non-neutral or connected (neutral exceptions as above) | Definite loss: no target mapping, defaults used | Yes |
| → `PxrSurface` | Subsurface Radius/Scale | No target mapping; active conditions as in SSS | Definite loss: target defaults; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Fuzz Roughness (`sheen_roughness`) | No target mapping; source fuzz weight connected/non-zero or `sheen_roughness` connected | Definite loss: target default; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight (joint path) | Source value non-neutral or connected | Approximation/manual check: extra non-equivalence warning; non-zero `coatWeight` also gets a missing-mapping WARN | Yes |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | Source weight connected and wired successfully | Manual check: Redshift may ignore the shader input | Yes |
| → `RedshiftOpenPBRMaterial` | Emission Weight (`emission_weight`) | Connected weight and f=683 (units on) or 1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `VRayMtl` | Emission Weight (`emission_weight` → `illumColor`) | Connected color with effective weight `W×f ≠ 1` (f=1), or connected weight | Conditionally preserved/definite loss: available color retained; weight not folded or dynamic driver lost; static weight 0 sets black without warning | Yes (when triggered) |
| → `VRayMtl` | Subsurface Radius/Scale | Target lacks radius/scale; active conditions as in SSS | Definite loss: target default scattering settings; active WARN, inactive batch INFO | Yes / Batch INFO |

<a id="redshiftopenpbrmaterial"></a>
### Redshift / RedshiftOpenPBRMaterial

All attributes map directly. Converting among `RedshiftMaterial` and `RedshiftStandardMaterial` on the same renderer reuses existing bump/normal and CC chains and does not convert displacement.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiStandardSurface` | Emission Luminance (`emission_luminance`) | Connected weight and f=1/683 (units on) or 1/1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `aiOpenPBRSurface` | Emission Luminance (`emission_luminance`) | Connected weight and f=1000/683 (units on) or 1 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `PxrSurface` | Emission Luminance (`emission_luminance`) | Connected weight and f=1/683 (units on) or 1/1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `PxrSurface` | Metallic (`base_metalness`) | Constant or texture metalness present (including 0) | Approximation: joint model writes reflection parameters; warns individually; CC-driven metallic/weight is not approximated and warns | Yes |
| → `PxrSurface` | Specular Weight/Color, Coat Weight/Color/IOR | Source value non-neutral or connected (neutral exceptions as above) | Definite loss: no target mapping, defaults used | Yes |
| → `PxrSurface` | Subsurface Radius/Scale | No target mapping; active conditions as in SSS | Definite loss: target defaults; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Fuzz Roughness (`fuzz_roughness`) | No target mapping; source fuzz weight connected/non-zero or `fuzz_roughness` connected | Definite loss: target default; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight (joint path) | Source value non-neutral or connected | Approximation/manual check: extra non-equivalence warning; non-zero `coatWeight` also gets a missing-mapping WARN | Yes |
| → `RedshiftMaterial` | Emission Luminance (`emission_luminance`) | Connected weight and f=1/683 (units on) or 1/1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | Source weight connected and wired successfully | Manual check: Redshift may ignore the shader input | Yes |
| → `RedshiftMaterial` | Reflection | Render observation: reflection and emission act together | Manual check: may lift shadows and dim emission (scene dependent) | No |
| → `RedshiftStandardMaterial` | Emission Luminance (`emission_luminance`) | Connected weight and f=1/683 (units on) or 1/1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `VRayMtl` | Emission Luminance (`emission_luminance` → `illumColor`) | Connected color with effective weight `W×f ≠ 1` (f=1/683 or 1/1000), or connected weight | Conditionally preserved/definite loss: available color retained; weight/scale/dynamic driver loss; static weight 0 sets black without warning | Yes (when triggered) |
| → `VRayMtl` | Subsurface Radius/Scale | Target lacks radius/scale; active conditions as in SSS | Definite loss: target default scattering settings; active WARN, inactive batch INFO | Yes / Batch INFO |

<a id="vraymtl"></a>
### V-Ray / VRayMtl

`VRayMtl` maps every common attribute except `subsurfaceRadius`, `subsurfaceScale` and `emissionWeight`; `emissionColor` is folded into `illumColor`. The following two rows apply to all 6 targets when this material is the source:

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → All 6 targets | Specular/Coat/Fuzz Glossiness (`reflectionGlossiness`, `coatGlossiness`, `sheenGlossiness`) | Source `useRoughness=0` (Glossiness mode) | Conditionally preserved: constants converted as `1−x`; connected values get a new `reverse` before each target input for exact inversion; if `reverse` creation/wiring fails, the uninverted connection is kept and WARN is issued; if reading `useRoughness` fails, only a WARN log is written and inversion is assumed (not added to `issues`); converting back to V-Ray sets target `useRoughness=1`, so the original Glossiness mode is not preserved | Partial |
| → All 6 targets | Legacy SSS (`sssOn`, etc.) | Source uses Legacy SSS | Definite loss: only `translucencyAmount`/`translucencyColor` are read; `sssOn`/`translucencyMode` are not inspected; old SSS parameters are not migrated | No |

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Self-Illumination (`illumColor`) | Source is folded color | Definite loss of original independent factors: static pure black sets target weight 0; other constants or connected color set target weight f (1000 in this direction); effective emission is preserved for the current color; original color/weight and muted textures cannot be recovered | No |
| → `aiOpenPBRSurface` | Subsurface Radius/Scale | Source lacks radius/scale; active when source `translucencyAmount` is connected/non-zero or unreadable | Definite loss: target default radius/scale; active WARN, inactive batch INFO (see SSS) | Yes / Batch INFO |
| → `aiStandardSurface` | Self-Illumination (`illumColor`) | Source is folded color | Definite loss of original independent factors: static pure black sets target weight 0; other constants or connected color set target weight 1 (f=1); effective emission preserved | No |
| → `aiStandardSurface` | Subsurface Radius/Scale | Source lacks radius/scale; active conditions as in SSS | Definite loss: target default radius/scale; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Self-Illumination (`illumColor` → `glowColor`/`glowGain`) | Source is folded color | Definite loss of original independent factors: static pure black sets target weight 0; other constants or connected color set target weight 1 (f=1); effective emission preserved | No |
| → `PxrSurface` | Metallic | Source `metallic` goes through target joint-model approximation | Approximation: warns individually; CC-driven metallic/weight is not approximated and warns | Yes |
| → `PxrSurface` | Specular Weight/Color, Coat Weight/Color/IOR | Source value non-neutral or connected (neutral exceptions as above; non-zero `coatWeight` also gets a joint warning) | Definite loss: no target mapping, defaults used | Yes |
| → `PxrSurface` | Fuzz Roughness (`sheenGlossiness`) | No target mapping; source fuzz weight (`sheenColorAmount`) connected/non-zero or `sheenGlossiness` connected | Definite loss: target default; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `PxrSurface` | Subsurface Radius/Scale | Both sides lack radius/scale | Definite loss: both sides use their own defaults; no limitation notice | No (no notice) |
| → `PxrSurface` | Opacity / Transmission Weight / Coat Weight (joint path) | Source value non-neutral or connected (`opacity≠1`, `transmissionWeight≠0`, `coatWeight≠0`) | Approximation/manual check: extra warning that presence vs RGB opacity, glass reflection/refraction, and independent coat weight are not equivalent | Yes |
| → `RedshiftMaterial` | Self-Illumination (`illumColor`) | Source is folded color | Definite loss of original independent factors: static pure black sets target weight 0; other constants or connected color set target weight 1; effective emission preserved | No |
| → `RedshiftMaterial` | Subsurface Radius/Scale | Source lacks radius/scale; active conditions as in SSS | Definite loss: target default radius/scale; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `RedshiftOpenPBRMaterial` | Self-Illumination (`illumColor`) | Source is folded color | Definite loss of original independent factors: static pure black sets target weight 0; other constants or connected color set target weight f (683 or 1000 in this direction, depending on units); effective emission preserved for the current color | No |
| → `RedshiftOpenPBRMaterial` | Subsurface Radius/Scale | Source lacks radius/scale; active conditions as in SSS | Definite loss: target default radius/scale; active WARN, inactive batch INFO | Yes / Batch INFO |
| → `RedshiftStandardMaterial` | Self-Illumination (`illumColor`) | Source is folded color | Definite loss of original independent factors: static pure black sets target weight 0; other constants or connected color set target weight 1; effective emission preserved | No |
| → `RedshiftStandardMaterial` | Subsurface Radius/Scale | Source lacks radius/scale; active conditions as in SSS | Definite loss: target default radius/scale; active WARN, inactive batch INFO | Yes / Batch INFO |

<a id="pxrsurface"></a>
### RenderMan / PxrSurface

`PxrSurface` lacks direct mappings for `metallic`, `specularWeight`, `specularColor`, `coatWeight`, `coatColor`, `coatIor`, `subsurfaceRadius`, `subsurfaceScale` and `fuzzRoughness`; `metallic` is replaced by the joint model. The two declared limitation messages are `Review mean free path and scene units.` (SSS) and `Cone angle and roughness are not interchangeable.` (Fuzz). Same-type conversion is skipped.

The following limits apply to all 6 targets when this material is the source (the target column says “All 6 targets”):

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → All 6 targets | Metallic (reverse inference) | Source `PxrSurface` metallic model | Approximation/manual check: template/parameter/texture checks reject and skip inference, leaving target metallic at default; success recovers approximate inputs and warns about matched family, degeneracy, non-unique recovery or static statistics; at least one WARN per conversion | Yes |
| → All 6 targets | Specular Weight/Color, Coat Weight/Color/IOR | Source has no mapping | Definite loss: target uses defaults; no missing-mapping warning | No (manual check) |
| → All 6 targets | Subsurface Radius/Scale | Source has no mapping; see SSS for the 5 complete-SSS targets; both sides lack it for `VRayMtl` | Definite loss: target defaults; active WARN / inactive batch INFO on 5 directions; no notice toward `VRayMtl` | Yes / Batch INFO (No toward `VRayMtl`) |
| → All 6 targets | Fuzz Roughness | Source has no mapping; all targets map it; source fuzz weight connected/non-zero (source has no `fuzzRoughness` mapping, so its connection cannot be detected) | Definite loss: target default; active WARN, inactive batch INFO | Yes / Batch INFO |
| → All 6 targets | Opacity / Transmission Weight (joint path) | Source value non-neutral or connected | Approximation/manual check: extra warning that presence vs RGB opacity and glass reflection/refraction controls are not equivalent; source has no `coatWeight` mapping, so no coat joint warning | Yes |

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiOpenPBRSurface` | Glow Gain (`glowGain`) | Connected weight and f=1000 ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `RedshiftMaterial` | Emission Weight (`emission_weight`) | Source weight connected and wired successfully | Manual check: Redshift may ignore the shader input | Yes |
| → `RedshiftOpenPBRMaterial` | Glow Gain (`glowGain`) | Connected weight and f=683 (units on) or 1000 (units off) ≠ 1 | Conditionally preserved: driver kept, scale not applied | Yes |
| → `RedshiftOpenPBRMaterial` | Specular Weight (target default specular) | Render observation: target keeps default specular | Manual check: areas with zero emission may still have brightness (scene dependent) | No |
| → `VRayMtl` | Emission (`glowColor` × `glowGain` → `illumColor`) | See the PxrSurface→VRayMtl table in Emission | Conditionally preserved/definite loss: degraded as tabulated | Yes (as tabulated) |

### Checks by target material

#### Target material prerequisites

For `VRayMtl` targets, failing to write material prerequisites `useRoughness=1` or `reflectionColor=(1,1,1)` is a critical failure; failing to write `translucencyMode=6` while processing `subsurfaceWeight` is also critical and aborts the material. `sssOn` is never modified. For `RedshiftMaterial` targets, failing to write material prerequisites `refl_brdf=1`, `coat_brdf=1` or the metallic-time prerequisite `refl_fresnel_mode=2` is critical.

#### Emission: RedshiftMaterial input looks connected but has no effect

Redshift may ignore shader inputs on `emission_weight`. The converter preserves Maya wiring and warns for any driver successfully connected to this input. Render tests confirmed ignored weight textures; the warning alone does not establish that animation will fail. Constant weights and color-only connections do not trigger it. Render areas with different weights. If needed, use a constant weight and incorporate the variation into emission color.

#### Metalness and reflections

- **Into `PxrSurface` (constant approximation).** Any constant metalness (including 0) writes reflection parameters through the configured Artistic Fresnel model and logs per-material WARN. Out-of-range constants are clamped with a warning; at `m=1` target base weight is unobservable; connected `baseColor` at intermediate `m` uses the linear texture mean for the specular face (falling back to `f0` if unreadable) with a warning; connected `baseColorWeight` uses the linear mean at intermediate `m` and is disconnected at `m=1`, with warnings; invalid weights assume `B=1` with a warning. If `metallic` or `baseColorWeight` has an upstream CC chain, it is not approximated and warns; a failed `baseColor` CC conversion fails the material. The joint path also warns for non-neutral/connected `opacity`, `transmissionWeight` and `coatWeight` (see tables above).
- **Into `PxrSurface` (texture approximation).** Only static non-interlaced PNGs (1-bit/8-bit grayscale or 8-bit RGB, ≤4096×4096, absolute path, neutral file settings, supported color space) are sampled; the direct transparency path additionally requires a Raw single-channel `outColorR` inverse-transparency plug and constant `baseColorWeight` 1. Otherwise a linear-mean constant fallback is used, or an unreadable map falls back conservatively to `m=0`; spatial metalness variation, local reflection mixing, color-space compensation, texture liveness and some low-metalness response are lost, each with WARN. Texture statistics are static; reconvert after editing the map.
- **Out of `PxrSurface` (reverse inference).** If template/switches/edge color/exponent/base color/specular face/weight checks fail, inference is rejected with WARN and target metallic is not written (target material default remains); base color and weight still transfer as ordinary attributes. Successful inference still warns: hand-built materials matching the same formula are indistinguishable; base color channels all near `f0` leave no independent metallic evidence; at `m=1` base weight is assumed 1; `diffuseGain=0` with `m<1` recovers weight 0; `m` near 1 is ill-conditioned; the texture family assumes canonical `outColorR` and forward approximation losses remain. See [metalness conversion conditions](reference/CONVERSION.md#metallic).

#### Cases worth rendering or checking even without a specific warning

- `PxrSurface` → `RedshiftOpenPBRMaterial`: target default specular response can brighten areas with zero emission.
- `RedshiftOpenPBRMaterial` → `RedshiftMaterial`: reflections can lift shadows while attenuating emission. Compare reflections with emission disabled, then restore emission and check brightness before considering any global adjustment.
- `PxrSurface` → other targets: source-missing `specularWeight`, `specularColor`, `coatWeight`, `coatColor` and `coatIor` use target defaults with no warning.
- `PxrSurface` ↔ `VRayMtl`: both sides lack SSS radius/scale and there is no limitation notice.
- `VRayMtl` source Legacy SSS, Thin Film on all materials, anisotropy rotation, `PxrSurface` MFP, other renderers' native procedural textures/utility nodes, legacy `RedshiftNormalMap` UV/flip/color-space settings, and unconfigured `colorCorrect` parameters all have no automatic warning; see the relevant sections.

The two render observations above come from [material render tests](verification/MATERIALS.md#emission-conversion); the magnitude depends on the scene.

## 2. Color correction nodes

Across renderers, skipping one parameter still preserves other representable parameters and wiring; within one renderer the original CC chain is reused without rewriting the network. When source and target modes differ, target write/readback fails or a guard fails, only that parameter is skipped with WARN `issues`; critical failures in target mode configuration/switching, node creation, input, output roles or mask fail the whole material and roll back the material's CC edges. If the source mode is missing, driven, unreadable, unmatched, ambiguous or unsupported (such as Redshift `xsiMode=true` or V-Ray `advanced_printer`), WARN is logged and no parameters are derived, but the target CC is still created and wired.

General rules:

- **Algorithms and ranges.** Cross-family algorithms (such as `hsv_scale` vs `midpoint_scale`, linear vs `power` contrast) log `algorithm_mismatch` / `unsupported_algorithm` and skip that parameter; `writable: false` parameters are detection/report only; failed `accepts`, `range` and derived-attribute guards skip that parameter with WARN.
- **Uniform RGB requirements.** Targets using scalar broadcast (such as Redshift `level`, V-Ray `broadcast_float`) or RenderMan uniform RGB controls reject non-uniform RGB or negative values (RenderMan gain/offset/contrast, etc.) and skip that parameter.
- **Output roles and mask.** Redshift and RenderMan CC have no Alpha output role; converting a CC chain carrying an alpha role to those targets fails critically with `output_role_missing`, creates no target CC and leaves the source network untouched. When `PxrColorCorrect` is the source, `inputMask` must exist, be unconnected, readable and equal to 1, otherwise conversion fails critically with `unsupported_mask`.
- **Parameter failures and derived recovery.** Ordinary target parameter write, readback or range-check failures log WARN `issues` and keep other parameters and wiring; however, linked derived parameter groups on the same native CC (such as V-Ray `advanced_gain` Gamma/contrast with `adv_base`/`adv_brightness`) attempt recovery on write/readback failure, and if recovery cannot be confirmed, `recovery_failed` is critical, aborting the material and rolling back its CC edges.
- **Sharing and old nodes.** Cross-renderer in-place replacement redirects all downstream connections (including unselected shared materials); old CC and intermediate nodes remain. Save the scene before converting. A batch shares one Undo chunk; a single-material failure only rolls back the CC edges rewritten by that material.

<a id="aicolorcorrect"></a>
### aiColorCorrect

Same-renderer (Arnold target) reuses the original CC chain without conversion.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `RedshiftColorCorrection` | Gain | Non-uniform RGB (target `level` is scalar broadcast) | Definite loss: gain skipped | Yes |
| → `RedshiftColorCorrection` | Offset | Non-neutral | Definite loss: target has no offset mapping; skipped | Yes |
| → `RedshiftColorCorrection` | Gamma / Contrast / Saturation / Hue | Any non-neutral (Saturation also limited by source `S∈[0,1]`) | Definite loss: target is detection-only/not writable; affected parameters skipped | Yes |
| → `VRayColorCorrection` | Saturation | S ≠ 1 | Definite loss: saturation skipped (algorithm mismatch/detection only) | Yes |
| → `VRayColorCorrection` | Contrast | Source pivot missing, unreadable or not equal to 0.5, or target selects `advanced_gain` | Definite loss: contrast skipped (pivot mismatch or linear/power algorithm mismatch) | Yes |
| → `VRayColorCorrection` | Gamma | Gamma not in {1.5, 2.0}, or `gain∈{1,1.25,2}`, `saturation=1`, `offset=0`, `contrast=1`, `hue=0` not met | Definite loss: Gamma skipped (source guard rejection; target `advanced_gain` also has combination guards and shares `adv_contrast` with contrast) | Yes |
| → `VRayColorCorrection` | Hue | Non-neutral when target selects `advanced_gain` | Definite loss: hue rotation skipped (hue is detection-only in that mode) | Yes |
| → `VRayColorCorrection` | Gain / Offset | Non-uniform RGB or outside the selected target mode range (`standard` offset [-1,1]; `advanced_gain` gain [-10,10], offset [-2,2]) | Definite loss: affected parameter skipped | Yes |
| → `PxrColorCorrect` | Saturation | S not in [0,1] (S>1 or S<0) | Definite loss: saturation skipped | Yes |
| → `PxrColorCorrect` | Contrast | Non-neutral | Definite loss: contrast skipped (linear does not match RenderMan power) | Yes |
| → `PxrColorCorrect` | Gamma | Gamma not in {1.5, 2.0}, or source combination guard not met | Definite loss: Gamma skipped | Yes |
| → `PxrColorCorrect` | Gain / Offset | Non-uniform RGB or negative value (RenderMan requires uniform non-negative) | Definite loss: affected parameter skipped | Yes |

<a id="redshiftcolorcorrection"></a>
### RedshiftColorCorrection

Source modes are `default` (`xsiMode=false, updatedMode=false`) and `updated` (`xsiMode=false, updatedMode=true`); `xsiMode=true` matches nothing and warns. A Redshift target only creates `default`; same-renderer conversion reuses the original chain.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiColorCorrect` | Contrast | Default / Updated: native Contrast ≠ 0.5 (common contrast ≠ 1) | Definite loss: both source and target are detection-only; contrast skipped | Yes |
| → `aiColorCorrect` | Saturation | Default: S ≠ 1; Updated: S not in [0,1] | Definite loss: saturation skipped | Yes |
| → `aiColorCorrect` | Gamma | Default: non-neutral; Updated: Gamma not in {1.5, 2.0}, Level not in {1,1.25,2}, or Arnold combination guard (other non-neutral parameters) not met | Definite loss: Gamma skipped | Yes |
| → `aiColorCorrect` | Hue | Non-neutral (source is detection-only in both modes) | Definite loss: hue rotation skipped | Yes |
| → `aiColorCorrect` | Gain | Updated: Level < 0 | Definite loss: gain skipped (source `accepts` rejects negative values) | Yes |
| → `VRayColorCorrection` | Contrast | Default / Updated: native Contrast ≠ 0.5 | Definite loss: contrast skipped | Yes |
| → `VRayColorCorrection` | Saturation | Default / Updated: S ≠ 1 | Definite loss: saturation skipped (V-Ray target saturation algorithm mismatch/detection only) | Yes |
| → `VRayColorCorrection` | Gamma | Default: non-neutral; Updated: source Gamma/Level guard not met | Definite loss: Gamma skipped | Yes |
| → `VRayColorCorrection` | Hue | Non-neutral (source is detection-only) | Definite loss: hue rotation skipped | Yes |
| → `VRayColorCorrection` | Gain | Level < 0 (Updated source rejects it) or Level < -10 / Level > 10 (Default / Updated outside target `advanced_gain` [-10,10]) | Definite loss: gain skipped | Yes |
| → `PxrColorCorrect` | Contrast | Default / Updated: native Contrast ≠ 0.5 | Definite loss: both source and target are detection-only (and algorithms differ); contrast skipped | Yes |
| → `PxrColorCorrect` | Saturation | Default: S ≠ 1; Updated: S not in [0,1] | Definite loss: saturation skipped | Yes |
| → `PxrColorCorrect` | Gamma | Default: non-neutral; Updated: source Gamma/Level guard not met | Definite loss: Gamma skipped | Yes |
| → `PxrColorCorrect` | Hue | Non-neutral (source is detection-only) | Definite loss: hue rotation skipped | Yes |
| → `PxrColorCorrect` | Gain | Level < 0 (Default source does not block it but RenderMan target requires non-negative; Updated source guard rejects it) | Definite loss: gain skipped | Yes |

<a id="vraycolorcorrection"></a>
### VRayColorCorrection

Source modes are `standard`, `advanced_gain` and `advanced_fstops`; `advanced_printer` is unsupported and warns. Targets try `advanced_gain` then `standard`; `advanced_fstops` is source-only. Source `advanced_gain` contrast depends on a linked `adv_base` that is positive and contrast ≥ 0.01; missing/driven/non-positive or out-of-range values skip contrast with WARN. Same-renderer conversion reuses the original chain.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiColorCorrect` | Saturation | Native Saturation ≠ 0 (common saturation ≠ 1) | Definite loss: saturation skipped (algorithm mismatch/detection only) | Yes |
| → `aiColorCorrect` | Contrast | `advanced_gain` (power does not match Arnold linear) or `advanced_fstops` (detection only), or `advanced_gain` `adv_base`/contrast guard failure | Definite loss: contrast skipped | Yes |
| → `aiColorCorrect` | Hue | Non-neutral in `advanced_gain` / `advanced_fstops` (detection only) | Definite loss: hue rotation skipped | Yes |
| → `RedshiftColorCorrection` | Saturation | Native Saturation ≠ 0 | Definite loss: saturation skipped | Yes |
| → `RedshiftColorCorrection` | Contrast | Non-neutral (Redshift target is detection-only; `advanced_fstops` source is detection-only) | Definite loss: contrast skipped | Yes |
| → `RedshiftColorCorrection` | Hue | Non-neutral (`standard` source is writable but target is detection-only; advanced modes are source detection-only) | Definite loss: hue rotation skipped | Yes |
| → `RedshiftColorCorrection` | Offset | Non-neutral | Definite loss: target has no offset mapping; skipped | Yes |
| → `PxrColorCorrect` | Saturation | Native Saturation ≠ 0 | Definite loss: saturation skipped | Yes |
| → `PxrColorCorrect` | Contrast | `standard` (linear does not match RenderMan power) or `advanced_fstops` (detection only); `advanced_gain` `adv_base`/contrast guard failure | Definite loss: contrast skipped | Yes |
| → `PxrColorCorrect` | Hue | Non-neutral in `advanced_gain` / `advanced_fstops` (detection only) | Definite loss: hue rotation skipped | Yes |
| → `PxrColorCorrect` | Offset | Negative value (RenderMan requires uniform non-negative) | Definite loss: offset skipped | Yes |
| → `PxrColorCorrect` | Gain | Negative gain in `advanced_gain` (RenderMan requires non-negative) | Definite loss: gain skipped | Yes |

<a id="pxrcolorcorrect"></a>
### PxrColorCorrect

Source mode `default`; `inputMask` must exist, be unconnected, readable and equal to 1, otherwise critical failure. The source HSV vector's value component must be 1, otherwise hue and saturation are both rejected by the source guard with WARN. `offset` depends on linked `outputMax = outputMin + 1`; missing or inconsistent values skip it with WARN. Same-renderer conversion reuses the original chain.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiColorCorrect` | Contrast | Non-neutral | Definite loss: contrast skipped (power does not match Arnold linear) | Yes |
| → `aiColorCorrect` | Gamma | Non-neutral but Arnold's Gamma∈{1.5,2.0} and gain/saturation/offset/contrast/hue combination guard not met | Definite loss: Gamma skipped | Yes |
| → `aiColorCorrect` | Saturation | S not in [0,1] | Definite loss: saturation skipped | Yes |
| → `aiColorCorrect` | Gain / Offset | Source guard failure: gain non-uniform/negative; offset non-uniform/negative, or `outputMax` missing/not equal to `outputMin+1` | Definite loss: affected parameter skipped | Yes |
| → `aiColorCorrect` | HSV value component | value component not 1 | Definite loss: hue and saturation both skipped | Yes |
| → `RedshiftColorCorrection` | Offset | Non-neutral | Definite loss: target has no mapping; skipped | Yes |
| → `RedshiftColorCorrection` | Gamma | Non-neutral (target is detection-only; source guard failure also skips) | Definite loss: Gamma skipped | Yes |
| → `RedshiftColorCorrection` | Contrast | Non-neutral (target is detection-only; source guard failure also skips) | Definite loss: contrast skipped | Yes |
| → `RedshiftColorCorrection` | Saturation | S ≠ 1 (valid [0,1) is target detection-only; S outside [0,1] is rejected by source guard) | Definite loss: saturation skipped | Yes |
| → `RedshiftColorCorrection` | Hue | Non-neutral (target is detection-only) | Definite loss: hue rotation skipped | Yes |
| → `RedshiftColorCorrection` | Gain | Source guard failure: non-uniform RGB/negative | Definite loss: gain skipped | Yes |
| → `VRayColorCorrection` | Saturation | S ≠ 1 | Definite loss: saturation skipped (algorithm mismatch/detection only) | Yes |
| → `VRayColorCorrection` | Gamma | Gamma not in {1.5,2.0} or gain∈{1,1.25,2}/offset=0 not met; or non-neutral together with contrast (shares `adv_contrast`) | Definite loss: Gamma skipped (cannot represent both with contrast on `adv_contrast`; conflicting parameter skipped) | Yes |
| → `VRayColorCorrection` | Contrast | Non-neutral together with Gamma (shares `adv_contrast`), or pivot/contrast guard failure (pivot ≤0, contrast <0.01, etc.) | Definite loss: contrast skipped (cannot represent both with Gamma on `adv_contrast`; conflicting parameter skipped) | Yes |
| → `VRayColorCorrection` | Offset | offset > 2 (outside `advanced_gain` [-2,2]; source already rejects negative) | Definite loss: offset skipped | Yes |
| → `VRayColorCorrection` | Gain | gain > 10 (outside `advanced_gain` [-10,10]; source already rejects negative) | Definite loss: gain skipped | Yes |
| → `VRayColorCorrection` | Hue | Non-neutral when target selects `advanced_gain` (hue is detection-only in that mode) | Definite loss: hue rotation skipped | Yes |
| → `VRayColorCorrection` | Gain / Offset / Gamma / Contrast | Source parameter guard failure (non-uniform RGB, negative value, inconsistent `outputMax`, HSV value≠1, contrast/pivot range, etc.) | Definite loss: affected parameters skipped | Yes |

<a id="colorcorrect"></a>
### colorCorrect

Maya `colorCorrect` is recognized only as a source CC (Maya has no material target, so it is never a conversion target). The configuration maps only 4 parameters, all `writable: false`: `gain→valGain`, `offset→colOffset`, `saturation→satGain`, `hue→hueShift`.

| Target | Attribute | Trigger | Conversion loss | Automatic warning |
|---|---|---|---|---|
| → `aiColorCorrect` | Gain / Offset / Saturation / Hue (only the 4 configured) | Any non-neutral (gain≠1, offset≠0, saturation≠1, hue≠0) | Definite loss: detection only, not written; without other critical failures the target CC is still created and wired with default/neutral parameters | Yes |
| → `RedshiftColorCorrection` | Gain / Offset / Saturation / Hue (only the 4 configured) | Any non-neutral | Definite loss: detection only, not written | Yes |
| → `VRayColorCorrection` | Gain / Offset / Saturation / Hue (only the 4 configured) | Any non-neutral | Definite loss: detection only, not written | Yes |
| → `PxrColorCorrect` | Gain / Offset / Saturation / Hue (only the 4 configured) | Any non-neutral | Definite loss: detection only, not written | Yes |

Unconfigured native Maya `colorCorrect` parameters (such as gamma or contrast) are not collected, reported or written and have no automatic warning; rebuild them manually in the target CC.

### How to check color adjustments

- **`RedshiftColorCorrection` (Updated) or `aiColorCorrect` → `VRayColorCorrection`**: Saturation calculations differ. At source Saturation `0`, color may return. At `0.7`, the desaturation is lost. `1` is neutral. Match saturation against the source and check gray levels. Look for `algorithm_mismatch` or `unsupported_algorithm` in the log.
- **`RedshiftColorCorrection` Contrast**: Both Default and Updated modes detect contrast without transferring it. Match shadow detail and highlight transitions manually.
- **RenderMan power contrast vs Arnold/standard V-Ray linear contrast**: Algorithms differ, so non-neutral contrast is skipped with WARN; `V-Ray advanced_gain` and `PxrColorCorrect` power contrast are compatible when the pivot is positive and guards are met.
- **Maya `colorCorrect`**: The input texture can still transfer, but the node's color adjustments are not copied. Rebuild the look using the source node as a reference.

See [color correction conversion](reference/COLOR_CORRECTION.md) for other combinations.

<a id="normals"></a>
## 3. Normals and bump

| Case | Impact/loss | Automatic warning |
|---|---|---|
| Same-renderer conversion (`aiOpenPBRSurface ↔ aiStandardSurface`, the 3 Redshift materials among themselves) | Reuses the existing bump/normal node and rewires the target material; does not copy nodes or change mode | No |
| Cross-renderer standalone node ↔ V-Ray inline attributes | Converts mode, Scale, input and output; old nodes remain. Node creation, Scale/mode write, input or output connection failure is critical and fails the material | ERROR on failure |
| Object-space normal → Arnold `aiNormalMap` or RenderMan `PxrNormalMap` | Target has no object-space switch; falls back to default tangent space. The texture is not rebaked; supply a map matching the target space | Yes (WARN issue) |
| Object-space normal → Maya, Redshift, V-Ray | Preserves object space and the switch value | No |
| Source normal space unknown (different node type or no space switch) | Target uses default mode/space | No |
| Legacy `RedshiftNormalMap` → cross-renderer materialized `file` | Keeps only the `tex0` path and creates a default `file`/`place2dTexture` (or reuses the old p2d); does not copy `repeats`, `wrap`, `uvSet`, `flipY`, `unbiasedNormalMap`, and does not set color space; check UVs and color space manually. An empty `tex0` is skipped without creating nodes | No (only materialization failure is critical ERROR) |
| Legacy `RedshiftNormalMap` → same renderer | Reuses the old node directly; no materialization | No |
| Source bump/normal has no usable input connection | Bump/normal conversion skipped | Yes (WARN issue `check embedded texture paths`) |
| Source mode or Scale read failure | Writes only a WARN log; Scale uses target default and mode may use default handling; not guaranteed to enter material `issues`; inspect manually | Partial (log WARN) |
| Embedded-path materialization failure (creating `file`, writing path, p2d creation/connection failure) | Whole material conversion fails; newly created nodes remain | Critical failure (ERROR) |

<a id="displacement"></a>
## 4. Displacement

| Case | Impact/loss | Automatic warning |
|---|---|---|
| Same-renderer conversion | Shading-engine displacement wiring is untouched; only the surface material switches | No |
| Arnold ↔ V-Ray (both native `displacementShader`) | Creates no new node and keeps the original connection; if source displacement sits on a different slot than the target, it stays on its source slot with a notice (current configs both use the standard slot) | WARN on slot mismatch |
| Cross-renderer into Arnold/V-Ray/Redshift/RenderMan | Creates the target displacement node and copies texture connection and Scale; multiple SGs of the same material sharing the same source texture and Scale reuse one target node | No |
| RenderMan → Arnold, Redshift or V-Ray | When the source displacement texture's upstream history matches RenderMan `native_patterns` (such as `PxrTexture`, `PxrDispTransform`), skips displacement conversion for that SG; the old connection remains on the source slot and the target renderer may have no displacement; history query failure is critical | Yes (WARN issue) |
| `PxrDisplace` vector inputs (`dispVector`, `modelDispVector`) connected or non-zero | Omits vector displacement and transfers scalar displacement only; inspecting vector inputs failure is critical | Yes (WARN issue) |
| Target Scale write failure | Target node keeps default Scale; check height manually | Yes (WARN issue) |
| Source Scale read failure | Uses default Scale 1.0 | Yes (WARN issue) |
| Source displacement node has no texture connection | Skipped; no empty node created (vector-input or Scale read issues still warn per their rows) | No (SKIP log, except other read issues) |
| Source read failure, target slot read failure or already connected to an unrelated node, node creation/texture connection failure, no usable output attribute, commit failure | Material conversion fails (displacement preparation aborts before any SG rewiring; commit failure participates in rollback); created nodes remain | Critical failure (ERROR) |

<a id="general"></a>
## 5. General limits

- **Shared upstream and old nodes.** Conversion does not copy textures or upstream nodes; target and source share the same `file`, utility and intermediate nodes, so editing a shared texture affects every material using it. Old source materials, bump/normal, CC, intermediate and displacement nodes all remain. Apart from the target material and real replacement nodes, the converter only creates a `reverse` for connected Glossiness-to-Roughness conversion, never helper nodes for other effects.
- **Alpha Is Luminance.** Runs only after material conversion and shading-engine commit succeed. For Arnold or V-Ray targets it traces upstream from mapped target attributes (skipping `opacity`, `displacementScale`, `displacementTexture`, depth limit 10) and enables `alphaIsLuminance` on found source `file` nodes; this modifies shared source `file` nodes and may affect other materials. Redshift and RenderMan targets skip it (DEBUG, no warning); cross-renderer export from a `PxrSurface` source also skips it (DEBUG). Locked/driven attributes or write failures log WARN and `issues`; query failures during tracing log WARN only and do not enter `issues`; the tool never unlocks attributes or disconnects drivers.
- **Texture output fallback.** If direct connection fails, `smart_connect` tries the node's `outColor` then `outAlpha`; a successful fallback logs INFO only and does not enter `issues`, and may change which texture output is used—inspect target wiring. When writing a color to a scalar target fails, it also falls back to the first channel with INFO only.
- **Type and value rules.** Scalars broadcast to `(v,v,v)` when written to color targets; non-finite scalars are refused with WARN; color/scalar write failures, missing target plugs, attribute read failures or unsupported value types log WARN and `issues`. A static pure-black source color with a static positive weight zeros the weight in memory with INFO only, no warning.
- **Anisotropy sign and rotation.** Arnold (`specularRoughnessAnisotropy`/`specularAnisotropy`) and RedshiftOpenPBR are unsigned `[0,1]`; V-Ray and RedshiftMaterial are signed `[-1,1]`. A negative value written to an unsigned target fails and logs WARN `issues`, losing direction; anisotropy `rotation` is never converted between any materials and has no automatic warning. IOR is copied directly with no refractive-index model conversion.
- **Foreign native nodes.** Cross-renderer export inspects only the upstream history of connected collected material attributes: matching another renderer's `native_patterns` (currently RenderMan's `PxrTexture`, `PxrRemap`, `PxrDispTransform`, `PxrMetallicWorkflow`, `PxrMix`, `PxrArithmetic`, `PxrLayer`, `PxrLayerMixer`) logs WARN `Native pattern ... may not evaluate in ...` without disconnecting or rewriting nodes; history query failure logs `Unverified upstream pattern` WARN. Other renderers declare no `native_patterns`, and their procedural textures/utility nodes or upstream nodes not connected to collected attributes are not detected; check manually.
- **Critical failure summary.** Target material prerequisite failure (Redshift `refl_brdf`/`coat_brdf` or metallic `refl_fresnel_mode=2`; V-Ray `useRoughness=1`, `reflectionColor=(1,1,1)` or SSS `translucencyMode=6`), bump/normal or displacement critical failure, CC critical failure (including failed derived-group recovery), unreadable shading-engine snapshot, unrelated connection in a target slot, or commit failure all set `converted=False`, log ERROR, skip new wiring and roll back rewritten CC edges/touched slots. Newly created nodes remain in the scene for inspection.
- **Manual-check list without warnings.** Thin Film; `PxrSurface` source-missing `specularWeight`/`specularColor`/`coatWeight`/`coatColor`/`coatIor`; `PxrSurface ↔ VRayMtl` SSS radius/scale; V-Ray Legacy SSS; `PxrSurface` MFP; anisotropy `rotation`; unconfigured Maya `colorCorrect` parameters; non-RenderMan renderers' native procedural textures/utility nodes; legacy `RedshiftNormalMap` UV/flip/color-space settings; color-to-scalar first-channel fallback and `smart_connect` output fallback; SSS radius/scale and `fuzzRoughness` that only log batch INFO when weight is static 0 and lost controls have no connections; emission color connections set black/dropped when static weight is 0 on a folded target (`VRayMtl`); Alpha Is Luminance skips on Redshift/RenderMan targets and `PxrSurface` source export; and the two render observations above (`PxrSurface → RedshiftOpenPBRMaterial` default specular, `RedshiftOpenPBRMaterial → RedshiftMaterial` reflection/emission interaction).
