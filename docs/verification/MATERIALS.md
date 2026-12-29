# Materials Conversion Verification

**English** | [简体中文](MATERIALS_zh.md)

## 1. Scope and Evidence Classes

This report consolidates the long-lived material-conversion verification by test topic. It covers two bodies of evidence: the joint metallic model for `PxrSurface`, and the multi-direction conversion and round-trip regression on the KitBash3D Storefronts scene. Results are organized by test topic rather than by renderer; renderer and material names identify the tested directions or configured data only.

| Evidence class | What it establishes | What it does not establish |
|---|---|---|
| **Formal converter** | Actual converter behavior: node creation, attribute transfer, source and target wiring, guard and warning reporting, batch undo, and scene round trips. Where stated, converted output was also rendered to measure image-level differences. | Pixel equivalence outside the listed scenes, lighting, cameras, textures, parameters and sample set, or equivalence of arbitrary hand-built networks. |
| **Prototype or reference experiment** | Model selection, coefficient fitting, calibration and controlled comparisons produced by scripts outside the production converter. | End-to-end converter batch behavior, full round-trip fidelity, or a general physical model. |

Formal forward-conversion renders are reported separately from prototype reference renders. The two use different test pipelines, so their numbers must not be mixed or averaged. Neither corpus is a final image-equivalence acceptance test.

<a id="metallic"></a>
<a id="metallic-verification"></a>

## 2. Metallic Model Verification

<a id="metallic-model"></a>

### 2.1 Model and Conditions

The material configuration for `PxrSurface` declares `material.metallic_model` instead of a direct `metallic` mapping. The native switches are set to mode `0`, model `1` and energy `1`, with a constant white edge color. The configured constants are `f0 = 0.04`, `dielectric_power = 4.2`, `metal_power = 3.15`, `mixed_power = 4.5` and `split = 0.8`. Whenever either side of a conversion declares this model, `metallic`, `baseColor` and `baseColorWeight` are consumed by the joint path rather than transferred as independent attributes.

For a constant metallic value `m` (clamped to `[0, 1]` with a warning when outside) and base color `C` with base-color weight `B`, the forward approximation writes:

- `diffuseColor = C`
- `diffuseGain = B × (1 − m)`
- `specularFaceColor = 0.04 × (1 − m) + C × m`
- `specularFresnelShape = 4.2 − 1.05 × m`

Every constant approximation reports a WARN issue: the Artistic Fresnel parameter mapping is approximate and requires render review. The conversion creates no arithmetic, pre-conversion, `PxrMetallicWorkflow`, compensation or other helper nodes; it writes target material attributes and connects existing scene plugs only. Source `file` nodes and their shared upstream settings are not modified.

<a id="metallic-formal"></a>

### 2.2 Formal Converter Verification

On seven reference texture sets, each with four test objects, the formal converter processed every object in two rounds through `Arnold → PxrSurface → Arnold`, for **112 material conversions**. This 112-conversion run is the formal converter verification; prototype round-trip checks are reported separately in Section 2.3. File paths, color spaces and `alphaIsLuminance` stayed unchanged. Metalness returned to the original file's `outColorR`. Only target materials and normal maps were added.

**Formal forward render measurement.** The first forward conversion was rendered using XPUCPU at **480×270**, roughness **0.3**, maximum **128** samples and serial jobs with **20 verified render threads** per job. Against existing Arnold references, **48,524 foreground pixels** were compared. During analysis only, the converted RenderMan render was multiplied by the calibration gain **1.021517**; this factor is not written to materials, textures or render settings. Positive percentage values mean the converted output is higher than the reference.

| Column | Definition |
|---|---|
| `Y_pct` | Relative difference in mean linear luminance, in percent. |
| `Y_RMSE` | Root-mean-square linear luminance difference. |
| `RGB_MAE` | Mean absolute linear RGB difference. |
| `Y_P99_pct` | Relative difference between the 99th percentile luminance values, in percent. |
| `R_pct`, `G_pct`, `B_pct` | Relative difference in the mean R, G or B channel, in percent. |

Rows marked `all` aggregate the four test objects and all 48,524 compared foreground pixels; floor and background are excluded.

| Asset | Region | Y_pct | Y_RMSE | RGB_MAE | Y_P99_pct | R_pct | G_pct | B_pct |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Metal022 | sphere | 0.07298 | 0.05851 | 0.02584 | -7.74045 | 17.16866 | -4.47195 | -10.477 |
| Metal022 | cube | 0.88064 | 0.03413 | 0.01297 | 13.21513 | 21.5666 | -4.95571 | -11.61891 |
| Metal022 | cylinder | 5.1718 | 0.03204 | 0.01266 | 19.06996 | 26.7971 | -0.84705 | -6.84059 |
| Metal022 | torus | -1.01949 | 0.05154 | 0.02626 | -11.18626 | 20.86813 | -6.78182 | -13.36449 |
| Metal022 | all | 0.61908 | 0.04692 | 0.01971 | -9.27791 | 19.76393 | -4.54398 | -10.76355 |
| Metal023 | sphere | 1.44703 | 0.05705 | 0.0253 | -4.12839 | 18.76149 | -3.29462 | -10.35951 |
| Metal023 | cube | 1.9736 | 0.0336 | 0.0127 | 19.78506 | 21.7518 | -3.70705 | -10.46965 |
| Metal023 | cylinder | 6.57346 | 0.03522 | 0.01274 | 20.66806 | 27.20998 | 0.71516 | -5.56994 |
| Metal023 | torus | 0.29824 | 0.05392 | 0.02598 | -10.91079 | 21.41825 | -5.37952 | -13.06704 |
| Metal023 | all | 1.93659 | 0.04704 | 0.01941 | -8.12648 | 20.77231 | -3.26953 | -10.31631 |
| Metal026 | sphere | 2.53092 | 0.04078 | 0.02031 | -4.1278 | 16.2945 | -1.07465 | -6.57372 |
| Metal026 | cube | -3.16745 | 0.05056 | 0.01283 | 12.09374 | 10.98139 | -7.03277 | -11.67753 |
| Metal026 | cylinder | 3.99584 | 0.03423 | 0.0101 | 11.75501 | 17.00917 | 0.51725 | -3.32176 |
| Metal026 | torus | -1.27376 | 0.05055 | 0.01916 | -12.8749 | 8.86548 | -3.86082 | -7.70159 |
| Metal026 | all | 0.92961 | 0.04398 | 0.016 | -6.19045 | 13.90399 | -2.48355 | -7.282 |
| Metal024 | sphere | 0.55606 | 0.03258 | 0.00955 | 2.28268 | 1.4033 | 0.32999 | 0.29709 |
| Metal024 | cube | -0.71469 | 0.03688 | 0.00896 | 5.64821 | 0.88056 | -1.12167 | -1.44218 |
| Metal024 | cylinder | -2.08137 | 0.03355 | 0.00599 | 5.56769 | -1.45893 | -2.21806 | -2.47883 |
| Metal024 | torus | 0.21874 | 0.03577 | 0.01332 | 1.66067 | 0.82753 | 0.06608 | -0.03666 |
| Metal024 | all | -0.00917 | 0.03447 | 0.00922 | -0.22758 | 0.88495 | -0.23767 | -0.36586 |
| Metal021 | sphere | 0.97192 | 0.03852 | 0.00989 | 6.47124 | -1.20689 | 1.48006 | 1.79861 |
| Metal021 | cube | 1.43613 | 0.04534 | 0.0081 | 13.85857 | 0.96604 | 1.60872 | 1.08205 |
| Metal021 | cylinder | -2.39748 | 0.03184 | 0.00535 | 11.52749 | -3.5408 | -2.0939 | -2.32554 |
| Metal021 | torus | 1.51261 | 0.03589 | 0.01174 | 1.87756 | -0.69391 | 2.03683 | 2.25847 |
| Metal021 | all | 0.80465 | 0.03883 | 0.00874 | 4.58947 | -1.00917 | 1.2447 | 1.34833 |
| Metal032 | sphere | -2.83283 | 0.03469 | 0.01363 | -3.45811 | -9.24017 | -1.43055 | -0.08267 |
| Metal032 | cube | -5.65824 | 0.03957 | 0.01152 | -1.29037 | -11.2805 | -4.34051 | -3.83665 |
| Metal032 | cylinder | -4.0195 | 0.03631 | 0.00787 | 3.12717 | -10.90659 | -2.53607 | -1.53981 |
| Metal032 | torus | -2.43691 | 0.04159 | 0.0181 | -5.36519 | -9.10928 | -0.96093 | 0.24148 |
| Metal032 | all | -3.29686 | 0.03748 | 0.01254 | -3.40775 | -9.68987 | -1.88274 | -0.73241 |
| Metal029 | sphere | -1.71503 | 0.01355 | 0.00421 | 0.34383 | -4.01868 | -1.19062 | -0.8661 |
| Metal029 | cube | 4.42722 | 0.03325 | 0.00438 | 36.92108 | 2.74737 | 4.79111 | 5.16681 |
| Metal029 | cylinder | -5.12972 | 0.02565 | 0.00294 | 31.42463 | -7.27781 | -4.55389 | -5.24771 |
| Metal029 | torus | 1.20316 | 0.01946 | 0.00602 | 4.01031 | -0.94 | 1.689 | 1.9987 |
| Metal029 | all | -0.36731 | 0.02364 | 0.00426 | 2.13317 | -2.51073 | 0.12455 | 0.35977 |

**Key observations.** The `all` mean-luminance differences for Metal022, Metal023, Metal026, Metal024, Metal021, Metal032 and Metal029 were **+0.62%, +1.94%, +0.93%, −0.01%, +0.80%, −3.30% and −0.37%**. The largest object-level mean difference was **+6.57%** (Metal023 cylinder); the largest negative object mean was **−5.66%** (Metal032 cube). Metal023 mean red was **+20.77%**, Metal029 cube luminance P99 was **+36.92%**, and Metal029 cylinder luminance P99 was **+31.42%**. These are in-sample forward-conversion measurements; the return path was checked for wiring only.

<a id="metallic-reference"></a>

### 2.3 Prototype Reference Comparisons

The following comparisons were produced by scripts outside the production converter. They did not perform an end-to-end converter batch round trip, and contained no workflow, invert, arithmetic, colorspace-conversion or baked-texture helper nodes. They describe model fitting and reference behavior, not formal converter acceptance.

<a id="metallic-roundtrip"></a>

**Prior repository-external prototype round-trip record.** Reopening seven prototype forward results and creating target materials on four subjects recovered **28/28** BaseColor and Metallic file node names, output plugs, color spaces and `alphaIsLuminance` values. Five repeated rounds created only **ten target materials**, created **no helper nodes**, and kept the old materials. This evidence comes from earlier prototype work outside the repository and is not formal converter round-trip or end-to-end batch acceptance.

In prototype renders with constant base color, default specular, IOR 1.5, white edge, Artistic mode, four test subjects and `B = 1`, the default reference was **+0.70%** overall with a maximum single-object absolute deviation of **2.84%**.

For constant metallic with a connected base-color texture, the prototype compared direct sharing against the linear-mean formula on Metal022. That test had no metallic texture and no normal map, reused only the original image node, and used no pre-converted EXR or arithmetic nodes:

| m | Specular face | Subject bias | Luminance RMSE |
|---|---|---:|---:|
| 0 | constant `0.04` | +3.02% | 0.02690 |
| 0.5 | direct base-color share | +21.26% | 0.07309 |
| 0.5 | constant formula with linear base-color image mean | −2.14% | 0.04961 |
| 1 | direct base-color share | −1.85% | 0.02845 |

Only `m = 0.5` was measured directly; treating the linear-mean approximation as optimal for every intermediate metallic value is not claimed.

Reference comparisons for seven ambientCG sets used Maya 2027 / RenderMan 28, the same three-point lights and camera, 480×270 resolution, roughness 0.3 and 48,524 compared subject pixels; the old scene floor and background were excluded.

| ambientCG material | Subject brightness bias | Worst object absolute bias | Subject red-channel bias |
|---|---:|---:|---:|
| Metal022 | +0.67% | 5.05% | +19.81% |
| Metal023 | +1.92% | 6.40% | +20.76% |
| Metal026 | +0.93% | 4.00% | +13.90% |
| Metal024 | −0.04% | 2.31% | +0.86% |
| Metal021 | +0.86% | 2.08% | −0.96% |
| Metal032 | −3.34% | 5.70% | −9.73% |
| Metal029 | −0.35% | 4.55% | −2.49% |

All seven pass the brightness-mean target, but Metal029 square P99 still differs by **+34.26%**. Metal032's 1-bit metalness image was expanded losslessly to 8-bit for the earlier reference; Metal029 reads its 1-bit PNG directly. The 0.8 split separates the observed mean groups of about 0.50–0.61 and 0.94–1, with a gap between samples. **0.8 is not an empirically validated general boundary.** The grouping was chosen after seeing these seven sets (in-sample fit) and must not be extrapolated to low metalness, animated maps, UDIM, arbitrary texture channels, signed or independently varying alpha, or other lighting. Red-channel deviations can be large even when brightness bias is small, so renders must be reviewed instead of relying on mean brightness alone.

<a id="metallic-boundaries"></a>

### 2.4 Tested Conditions and Counterexamples

Model formulas, configuration fields, texture-statistics restrictions, reverse-inference rules and fallback behavior are specified in the [metallic section of the conversion reference](../reference/CONVERSION.md#metallic) ([简体中文](../reference/CONVERSION_zh.md#metallic)); this section does not repeat them. The tested limits retained in this report are:

- **Accepted single-channel condition.** The inverse-transparency path was exercised with a verified Raw single-channel grayscale `file.outColorR` and unit constant base-color weight. A single-channel probe matched sampled positions to about **1.2×10⁻⁷**.
- **Counterexample.** A packed RGBA texture with transparency fixed at about **0.25** while R varied disproved assuming alpha or inverse transparency equals metalness in general. Such input does not connect the inverse-transparency output and reports the loss through the documented fallback.
- **Rejection and loss reporting.** Reverse inference rejects non-matching templates or mismatches instead of guessing; degenerate constant-family cases and hand-built materials that merely match the graph are warned, not trusted as proof of original intent. Unreadable or unsupported textures, connected color correction, unverified plugs and non-unit weights use the documented WARN fallback rather than silent approximation. Approximation warnings remain mandatory, shared source `file` nodes are never modified, and no helper nodes are created. Statistics and fitted constants are static, so texture edits require reconversion.

<a id="kb3d"></a>
<a id="kb3d-verification"></a>

## 3. KitBash3D Storefronts Conversion and Round Trips

- Scene: KitBash3D · Storefronts, `kb3d_storefronts-arnold.ma`.
- Recorded on 2026-12-16 at revision `5e7f029`.
- Environment: Maya 2024, MtoA 5.5.6.2, Redshift 2026, V-Ray 7.
- Acceptance scope: material conversion, attribute and connection checks, batch undo and round-trip values. No rendering was performed for this regression.

<a id="kb3d-method"></a>

### 3.1 Scene and Method

The original scene contained **447 meshes**, **44** Arnold Standard Surface materials, **44 shading groups** and **185 file nodes**. All texture paths resolved. The other five source material types were generated in memory from the original 44 materials. These cases cover only a subset of the networks an artist might build directly in the other representations.

For each source type, the test converted its 44 materials to each of the other five types and then back. Each direction covered 44 materials.

<a id="kb3d-results"></a>

### 3.2 Acceptance Results

| Check | Observed result |
|---|---|
| Same-type conversion | All **264** additional cases across six groups were skipped as expected. |
| Conversion and assignment | All **1,320** target types and surface connections were correct. The 44 shading groups retained all **5,578** membership entries and their original displacement connections. |
| Parameters and textures | Checked **27,450** shared static parameters and **5,550** texture inputs. File paths, color spaces and Alpha Is Luminance settings stayed unchanged. |
| Normals | All **44** normal networks per direction retained the expected texture source, wiring, tangent-space mode and strength. |
| Direct conversion | Another **176** direct conversions covered both Arnold types to and from V-Ray. The checked results matched the main conversion run. |
| Undo and regression | One undo per batch restored the checked state in all **62** batches. All **1,320** target snapshots matched the baseline before the package migration. Generated normal node names were ignored, and wiring was checked separately. |

<a id="kb3d-roundtrips"></a>

### 3.3 Round-Trip Results and Differences

After conversion to an intermediate type and back, **1,109** of **1,320** cases matched all checked values; the remaining **211** differed only in parameters of inactive channels. Each cell below counts how many of the 44 materials recovered all checked values after conversion to the intermediate type and back. A lower count indicates a change in stored values after a successful conversion.

| Source | Via V-Ray | Via each other target |
|---|---:|---:|
| `aiStandardSurface` | 3/44 | 44/44 |
| `aiOpenPBRSurface` | 0/44 | 44/44 |
| `RedshiftMaterial` | 3/44 | 44/44 |
| `RedshiftStandardMaterial` | 3/44 | 44/44 |
| `RedshiftOpenPBRMaterial` | 0/44 | 44/44 |
| `VRayMtl` | Same type skipped | 44/44 |

- **Emission.** V-Ray combines color and weight. For each source converted through V-Ray, 41 inactive colors returned as black instead of white with weight still at zero. AtlasBanners, AtlasBannersB and LightsTA retained their emission textures. Effective emission matched in all 1,320 cases.
- **Subsurface scattering (SSS).** The current V-Ray mapping omits `subsurfaceRadius` and `subsurfaceScale`. Both OpenPBR types returned from V-Ray with the target default scale `(1, 0.5, 0.25)` in place of `(1, 1, 1)`. All SSS weights were zero. Conversion logged one INFO notice per affected batch.
- **Distinct inactive-channel differences.** Of 205 emission differences and 88 SSS differences, 82 overlapped, giving 211 distinct cases.
- **Opacity.** AtlasBanners, AtlasBannersB and LeafAtlas switched between `outAlpha` and `outColor` on the same opacity texture when converting between Arnold OpenPBR and V-Ray. Each round trip restored the original plug.

<a id="kb3d-limits"></a>

### 3.4 Applicability Limits

- Only the Arnold scene was natively authored. The other five source types were generated in memory from its 44 materials, so the round trips do not cover every native Redshift, V-Ray or OpenPBR network an artist might construct.
- The 211 round-trip differences concern stored parameters of inactive channels; effective emission matched throughout. This is not an image-level equivalence finding.
- The direct-conversion check covers the two Arnold material types with V-Ray; it does not by itself extend acceptance to arbitrary other directions or user networks.
- All counts and directions are tied to the recorded scene, material configurations and software versions. Configuration or renderer changes require retesting.

<a id="emission-conversion"></a>
## 4. Emission Conversion Verification

### 4.1 Scope, Conditions, and Evidence Classes

- Validation date: 2026-12-29. Coverage includes emission scaling, folding, scene settings snapshots, warnings and the glossiness inversion exception.
- 973 pure Python tests passed, including 69 in `tests/test_emission_scale.py` covering configuration, snapshots, scaling, folding and dynamic weight warnings.
- Maya non-render integration suite: Maya 2027 `mayapy` (Python 3.13.9) `mayapy -m unittest discover -s tests/mayapy -t tests -v` **174 passed**; loaded plugins Arnold 7.5.4.0 / MtoA 5.6.4, Redshift 2027.1.0, V-Ray 7.50.02, RenderMan 28.0 / RfM 28.0, using the ACEScg rendering space and OCIO ACES configuration. No render was executed in this round; evidence covers converter behavior, attributes/connections/readback, warnings and undo only; see 4.5.

### 4.2 Configuration Declarations, Scene Snapshots, and Read Errors

| Material | Declaration | Scene attribute and validated default divisor |
|---|---|---|
| `aiOpenPBRSurface` | `kind: "number"` | `defaultArnoldRenderOptions.nitsPerUnit` (`aiOptions`), default `1000` when node missing |
| `RedshiftOpenPBRMaterial` | `kind: "switch"` | `redshiftOptions.enableUnits` (`RedshiftOptions`), `683` on / `1000` off, default `683` when missing |
| Other five materials | Omitted | Fixed `1`; `VRayMtl` keeps its existing `fold_weight` |

- Structural validation rejects non-finite values, non-positive divisors, booleans/strings, missing fields, and incomplete switch mappings; `ConfigValidator` on Maya 2027 uses `attributeQuery(attr, type=node_type, ...)` to verify attribute existence and numeric/boolean type, and live config validation reports no ERROR/WARN.
- Pure-Python and `mayapy` tests confirm that both OpenPBR settings nodes are absent in clean scenes, conversion uses validated defaults and does **not create** settings nodes, existing non-default values (such as Arnold `nitsPerUnit=250`) are read and applied, and unreadable nodes, missing attributes, zero/negative/`NaN`/string values, or non-boolean switches skip that material's emission writes with WARN plus `issues` instead of passing wrong values through. A batch shares a lazy settings snapshot read once per setting and cleared after success or exception; standalone conversions read fresh; `AttributeConverter._emission_snapshot is None` after completion or error.
- End-to-end numeric sample: `aiStandardSurface` strength 5 → `aiOpenPBRSurface` (default divisor 1000) `emissionLuminance=5000` → `RedshiftOpenPBRMaterial` `3415` with units on / `5000` with units off → `aiStandardSurface` `5`; weight 6 and HDR colors write 6000 without clamping to 1; source/target direction follows `f = D_target / D_source`. Conversion does not switch `enableUnits`, set `nitsPerUnit`, or persist scene units/preferences.
- Zero weights and static black colors follow existing zeroing; connected colors or animation whose current frame is zero keep their driver; folded `VRayMtl` color connections derive independent target weight from divisor `f` and retain the connection; shared `emissionColor` CC replacement keeps the old CC and redirects shared consumers to the new CC.

### 4.3 Four Representation Combinations, Dynamic Inputs, and Loss Warnings

- Independent → independent: color is preserved, static weight writes `W × f` (no clamp); dynamic weight keeps its connection and logs a per-material WARN issue for the unapplied multiplier when `f ≠ 1`.
- Independent → folded: static `C × W × f` writes directly; static weight 0 outputs black even with a connected color; a connected color with effective weight `W × f = 1` passes exactly (including CC); other cases retain the usable color and report the unfolded weight, unapplied multiplier, or lost dynamic driver per material.
- Folded → independent: color transfers unchanged, static pure black weight 0, other constants and connected weights `f`; folded → folded: constant `C × f`, connected color retained, WARN for unapplied multiplier when `f ≠ 1`.
- The three `PxrSurface → VRayMtl` weight-loss cases (connected color + static weight 0.5, connected color + dynamic weight, static color + dynamic weight) in real Maya 2027 all retain the usable color and connection, emit the matching loss WARN, and create no `multiplyDivide` or other helper node.
- With V-Ray `useRoughness=0`, reflection, coat and sheen glossiness constants use `1 - x`. Each connected channel gets a `reverse` immediately before its target plug. Roughness mode passes through, and diffuse roughness is never inverted.
- The 42 cross-material direction matrix passes on Maya 2027 with all plugins loaded, covering static weights/colors and folded targets; no direction created `multiplyDivide`, `reverse`, `multDoubleLinear`, or other forbidden nodes. Structured warnings reach `result.issues` and WARN logs; critical CC/SG transaction and rollback semantics remain intact, and batch undo restores in one step.

### 4.4 Five-Round Continuous Round Trips, Node Creation Recording, and Scene Differences

Non-render `mayapy` tests ran five consecutive conversion rounds (five scenarios, 25 rounds total) for dynamic weight, two textures, V-Ray folding, and glossiness inversion. From the first conversion, wrappers recorded every `shadingNode`/`createNode`/`delete` call (including nodes created temporarily then deleted), and each round compared scene node differences, SG wiring, and shared upstream state:

| Scenario | Result class | Five-round behavior |
|---|---|---|
| `aiStandardSurface ↔ aiOpenPBRSurface` dynamic weight connection | Warning compromise | Every round keeps the weight connection and static color; 1000 / 0.001 multipliers cannot be applied without nodes and each round logs WARN for the unapplied multiplier; source upstream and original material stay unchanged |
| `aiStandardSurface ↔ RedshiftMaterial` two textures (one `file` each for color and weight) | Exact conversion | Both connections point to the original texture plugs every round with no emission-multiplier warning; both `file` node properties/original connections stay unchanged |
| `VRayMtl ↔ aiOpenPBRSurface` folded color connection (both 1000 and 1/1000 multipliers) | Exact conversion | Connection and target weight keep the effective emission multiplier at 1 every round; no loss warning; shared texture unchanged |
| `aiStandardSurface ↔ VRayMtl` static folded constants | Exact conversion | Effective emission `(0.2, 0.3, 0.4)` matches every round; folding cannot restore independent factors but emits no loss warning |
| `VRayMtl ↔ aiStandardSurface` | Exact | An existing `multiplyDivide` supplies 0.2. One initial `reverse` outputs 0.8. Returning to V-Ray enables roughness mode and preserves that connection. |

Each round checks the target material, SG wiring and original shared inputs. Only the first glossiness conversion may add one `reverse`. Other rounds allow only the target material. Creating and deleting temporary nodes is forbidden.

### 4.5 End-to-end emission renders

The production converter created target materials and committed shading group wiring. Source and target scenes were rendered separately and compared using linear EXR patches. One animated case used two frames, yielding 26 pairs (52 EXRs) across 25 cases. Exact passes required both nonzero RGB relative L2 ≤ 0.1% and maximum absolute zero-sample error ≤ 0.00001. Scoring used raw pixels without subtracting specular baselines.

- **17 exact passes** included Arnold `nitsPerUnit` values of 1000 and 250, both Redshift OpenPBR unit states and static V-Ray emission folding.
- **5 expected compromises** produced conversion warnings. Samples with weight 0.5 were about twice as bright in two textured V-Ray folding cases. Some samples fell to about 1/1000 brightness in two Arnold driven or animated cases. The Arnold OpenPBR to `RedshiftMaterial` case also showed ignored shader weights. These cases are excluded from exact passes.
- **3 failures** are listed below with raw errors. Relative L2 is a ratio.

| Direction | Relative L2 | Maximum absolute zero error | Observation |
|---|---:|---:|---|
| `PxrSurface → RedshiftOpenPBRMaterial` (units on) | 0.000631 | 0.001948 | Default specular response exceeded the zero tolerance |
| `RedshiftOpenPBRMaterial → RedshiftMaterial` | 1.845 | 0.008719 | Nonzero baseline and attenuation associated with the reflection model |
| `aiStandardSurface → RedshiftMaterial` (textured) | 0.5322 | 0.001956 | Static baseline and attenuation; ignored shader connections for dynamic weights |

Redshift logs explicitly reported unsupported shader connections on `emission_weight`. The [configuration warning](../reference/CONFIGURATION.md) added after rendering passed Python tests. It preserves Maya wiring and does not correct pixels. Results cover the tested scenes only; arbitrary lighting, extreme inputs and complete material networks remain outside this scope.

All 52 serial renders passed CPU thread checks. EXR metadata for Arnold (27) and V-Ray (7) and RenderMan logs (4) reported 20 render threads. All 14 Redshift CUDA logs reported a CPU support limit of 20. The exempt GPU initialization OptiX compilation pool reported 24 job threads with peak concurrency of 6–10.

## 5. Cross-Topic Limitations and Non-Claims

- Formal metallic renders are in-sample forward measurements. The return path in the 112-conversion run was checked for wiring only, not for rendered appearance.
- Prototype reference results are not production-converter acceptance evidence and cannot be combined numerically with formal measurements. This includes the 28/28 reopen record and the five-round, ten-material check.
- The metallic approximation is not exact metalness. It requires render review, valid static texture statistics and the documented format, adjustment, path, color-space and topology conditions.
- The 0.8 split, exponents, constant formulas and calibration gain are fitted to limited samples and are not a general physical calibration or a universal renderer range limit.
- The KB3D regression establishes conversion, wiring, parameter, normal, undo and stored-value round-trip behavior for the recorded scene; it does not establish pixel equivalence or complete coverage of native authoring patterns.
- No result in this report establishes equivalence for arbitrary combinations, low-metalness input sets, animated maps, UDIM, arbitrary texture channels, signed or independently varying alpha, other lighting, or scenes and configurations outside those tested.

## 6. Related Documents

- Project overview: [English](../../README.md) · [简体中文](../README_zh.md)
- Conversion reference: [English](../reference/CONVERSION.md) · [简体中文](../reference/CONVERSION_zh.md)
- Compatibility guide: [English](../guide/COMPATIBILITY.md) · [简体中文](../guide/COMPATIBILITY_zh.md)
- Color correction verification: [English](COLOR_CORRECTION.md) · [简体中文](COLOR_CORRECTION_zh.md)
