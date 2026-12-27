# Color Correction Conversion Verification Report

**English** | [简体中文](COLOR_CORRECTION_zh.md)

<a id="cc-verification"></a>

## 1. Scope and acceptance

This report records the conditions, methods, measured results and applicability of color correction (CC) conversion verification. It combines three separate evidence sets:

1. **Live-scene conversion and network-level checks** (Maya 2024): parameter mapping, actual attribute readback, in-place replacement, shared/serial topology, issue reporting and cross-stage failure propagation. These checks performed no rendering and do not establish final image or pixel equivalence.
2. **Three-way color chart and synthetic board** (Maya 2024): rendered linear RGB comparisons against Redshift 2027.1.0 `updated` mode, used to set and bound the measurable color-mapping acceptance limit.
3. **24-patch six-direction cross-validation experiment** (Maya 2027 with RenderMan 28.0): 24 synthetic ACEScg patches compared across RenderMan, Arnold, Redshift `updated` and V-Ray in all six pairwise directions.

Acceptance limits:

- Live-scene verification checks parameters, readbacks, networks, shading-group (SG) wiring and issues only. It does not accept image appearance.
- Three-way color chart and the 24-patch six-direction cross-validation experiment use **linear RGB per-channel absolute error ≤ 0.05 (inclusive)**, judged on unrounded values. For the six-direction experiment the score is the largest absolute difference over 72 unrounded linear RGB patch means (24 patches × 3 channels), with no evaluation-side clamping and no bypass subtraction.
- The color-mapping limit applies to the measured mapping combinations only. It does not relax node wiring checks and is not a general renderer range limit.
- Statements marked **measured** come from recorded renders, attribute readback, write-call records or real-Maya checks. Statements marked **inferred** or **unverified** are behavioral interpretations, extrapolations or proposed-but-untested options; they are not acceptance evidence.

<a id="cc-methods"></a>

## 2. Experimental conditions and methods

<a id="cc-methods-live"></a>

### 2.1 Live-scene conversion

- Historical round: 2026-12-17, Maya 2024.
- Latest retest: 2026-12-19, baseline commit `343894c`. Environment: Maya 2024, Python 3.10.8, MtoA 5.5.6.2, Redshift 2027.1.0, V-Ray 7.40.02, lookdevKit 1.0, and OCIO `ACEScg`.
- The client scene was opened read-only. Only `RedshiftMaterial` was converted; eight `RedshiftStandardMaterial` nodes were excluded. The scene contained 203 materials and 53 source CCs. In the latest retest, 49 CCs participated in conversion; the other four served only excluded materials and remained unchanged.
- The original scene and reference files were never saved or modified. The original scene file and ten references retained matching hashes before and after the historical round; the source scene and all reference files retained matching hashes before and after the latest retest.
- Each target started separately in its own process from the original scene. Arnold and V-Ray each ran without saving the scene, modifying reference files, or rendering.
- CC in-place replacement, shared CC, serial CC and constant-input cases were verified in separate synthetic real-Maya scenes. Cross-stage failure propagation used six primary and eight supplemental cases. Checks recorded actual write calls rather than relying only on target attribute defaults. `read_failed` and `missing_attribute` used local fault injection; the other primary cases used real Maya nodes and properties.

<a id="cc-methods-chart"></a>

### 2.2 Three-way color chart and synthetic board

- **Three-way color chart:** 24 ACEScg ColorChecker 2014 patches compared with Redshift 2027.1.0 `updated` mode. For each patch, the mean linear EXR RGB over the central area was taken. The largest absolute channel difference among the 72 channel deltas was compared with the inclusive **0.05** limit on unrounded values. Target bypass error and Redshift default CC deviation from bypass were measured separately; no baseline subtraction was applied.
- **Synthetic board:** 30 additional inputs: 23 conventional 0–1 samples, five HDR samples and two samples with negative components. The contrast row uses a refitted straight line (center 0.5, slope about 0.784); other rows use the same candidate combinations as the color-chart test.
- **Brightness references:** four gain reference groups passed per target. Synthetic reference scenes are 64×64 full-frame flat planes. Only the Arnold synthetic reference scene disconnects the default `defaultArnoldRenderOptions.imagers` connection to disable default imager/denoise post-processing; V-Ray synthetic scenes are unchanged. Runs require a new empty output directory.
- **Full-scene previews** were a separate render-output-pipeline check. The converted scene contains only Redshift lights (not converted), and the source scene reports missing external textures: the Arnold preview showed a magenta silhouette on black and the V-Ray preview was near black. Neither is usable for appearance, lighting or pixel acceptance.

<a id="cc-methods-renderman"></a>

### 2.3 24-patch six-direction cross-validation experiment

The reference experiment used Maya 2027, RenderMan 28.0 / RfM 28.0 (`2437931`), Arnold 7.5.4.0 / MtoA 5.6.4, Redshift 2027.1.0 and V-Ray 7 (`vrayformaya`). RenderMan renders ran under a local non-commercial (NCR) synthetic research license. It compared 24 synthetic ACEScg patches in all six directions around RenderMan (RenderMan ↔ Arnold, RenderMan ↔ Redshift `updated`, RenderMan ↔ V-Ray), 42 links in total. Each link varies one parameter family. The RenderMan CC node has no alpha output; independent alpha is therefore unsupported and rejected, not tested.

Scoring and cell validity (measured):

- Score basis: real extracted 24-patch cells from Maya 2027 renders, 72 unrounded scene-linear ACEScg patch channel means per link. Model predictions were not substituted for measured cells.
- Score: maximum absolute per-channel error across the 72 values; threshold **0.05 inclusive**; no evaluation-side clamping; no bypass subtraction.
- Cell validity controls: bypass versus palette and neutral versus bypass residuals were far below the threshold; all values were finite.

| Source side | Version | Resolution | Bypass vs palette MaxAE | Neutral vs bypass MaxAE | Max standard deviation |
|---|---|---|---:|---:|---:|
| RenderMan | RenderMan 28.0 / RfM 28.0 @ 2437931 | 256×2080 | 0.00011719 | 4.47×10⁻⁸ | 1.48×10⁻⁷ |
| Arnold | Arnold 7.5.4.0 / MtoA 5.6.4 | 768×480 | 4.19×10⁻⁸ | 9.97×10⁻⁹ | 6.25×10⁻⁸ |
| Redshift | Redshift 2027.1.0 | 256×1120 | 0.00013043 | 3.29×10⁻¹⁰ | 1.72×10⁻⁸ |
| V-Ray | V-Ray 7 (`vrayformaya`) | 768×640 | 1.61×10⁻⁸ | 1.21×10⁻⁷ | 6.42×10⁻⁸ |

The RenderMan bypass residual ~0.000117 comes from half-float texture conversion in the experiment; it remains far below the 0.05 threshold.

An earlier exploratory cross-atlas attempt was rejected and not used as measurement: Arnold (512×640) and Redshift (256×1120) renders were spatially misaligned because Arnold projected logical `orthographicWidth` through film aperture (zoom/crop) and Redshift mapped `orthographicWidth` to orthographic height. Those misaligned cells showed bypass-versus-palette errors up to ~0.42 for Arnold and ~0.61 for Redshift and maximum standard deviations up to ~0.34. The adapters were corrected (Arnold horizontal film fit `filmFit=1`; Redshift scales `orthographicWidth` by pixel height/width so ortho height equals atlas height), and fresh builds and renders produced every cell reported here.

<a id="cc-live-verification"></a>

## 3. Live-scene and network verification results

<a id="cc-live-verification-historical"></a>

### 3.1 Historical live-scene verification (2026-12-17)

Each target started from the original scene; the original file and ten reference files kept matching hashes. Only `RedshiftMaterial` was tested; eight `RedshiftStandardMaterial` nodes were excluded. **Measured:**

| Check | Arnold `aiOpenPBRSurface` | V-Ray `VRayMtl` |
|---|---:|---:|
| Materials and SG wiring succeeded | 203/203 | 203/203 |
| CC effective-multiplier readback correct | 49/49 | 49/49 |
| Conversion failures | 0 | 0 |
| Materials with hints/issues | 46 | 41 |

53 source CCs were identified and 49 participated in the round. All 49 former Arnold gain mis-mappings and all 37 former V-Ray brightness overflow issues were resolved. These results verify parameters and connections, not overall image appearance.

At that time 38 materials involved parameters not yet converted: 36 saturation, one contrast and one gamma. The new mappings were not yet retested in the live scene in that round; see 3.2 for the 2026-12-19 retest.

Alpha Is Luminance was enabled in memory on nine shared `file` nodes across eight materials for Arnold and on three nodes across three materials for V-Ray. Sharing those textures can affect other connections using them.

Four gain reference groups passed per target. The synthetic/file-level render conditions and preview conditions are in 2.2. Full-scene previews showed magenta in Arnold and near-black output in V-Ray, so appearance acceptance failed; they check only the render-output pipeline.

<a id="cc-live-verification-current"></a>

### 3.2 Latest live-scene retest (2026-12-19)

Baseline commit `343894c`; environment in 2.1. Only `RedshiftMaterial` was converted; eight `RedshiftStandardMaterial` nodes were excluded. Arnold and V-Ray each ran in a separate process from the original scene without saving, modifying references or rendering. Source scene and all reference file hashes matched before and after. **Measured:**

| Check | Arnold historical | Arnold current | V-Ray historical | V-Ray current |
|---|---:|---:|---:|---:|
| Conversion succeeded | 203/203 | 203/203 | 203/203 | 203/203 |
| CC effective-multiplier verification | 49/49 | 49/49 | 49/49 | 49/49 |
| Conversion failures | 0 | 0 | 0 | 0 |
| Materials with issues | 46 | 1 | 41 | 37 |

Current conversion time (material conversion phase only): about **2.24 s** for Arnold and **2.27 s** for V-Ray. It excludes Maya startup, scene loading and full diagnostics and is not a fixed performance commitment.

- Both targets completed all 203 materials and their SG wiring. The scene contained 53 source CCs; 49 participated in conversion, while the other four served only excluded materials and remained unchanged.
- The former Arnold gain mis-mapping issue and the former 37 V-Ray Brightness out-of-range issues did not recur.
- All 36 Arnold `Saturation=0.7` values mapped correctly. The `Gamma=1.5 / Level=1.25` combination mapped correctly in both Arnold and V-Ray, and the V-Ray Gamma derived-parameter group read back as expected.
- Each target retained one non-neutral Contrast `not_writable` hint; V-Ray additionally retained 36 Saturation `unsupported_algorithm` hints. These current 37 V-Ray issues differ in cause from the historical 37 Brightness out-of-range issues. All remaining hints are expected degradation defined by the shipped configuration.

<a id="cc-replacement-verification"></a>

### 3.3 In-place CC replacement and cross-stage failure propagation

**CC in-place replacement (measured in real Maya synthetic scenes and the live scene).** Conversion preserved old CC nodes; target CCs took over upstream inputs and redirected downstream connections; the `layeredTexture` intermediate node stayed in place without cloning. Each target converted one actual participating `outColorR` component path correctly; the scene's other `outColorR` path belonged only to an excluded material and remained unchanged. No CC compensation or helper nodes were added. Shared CC, serial CC and constant-input cases were verified in separate synthetic real-Maya scenes; the live scene had one actual participating component path per target.

**Cross-stage failure propagation (measured).** Six primary and eight supplemental cases verified that:

- Neutral Contrast allowed Gamma to be written.
- Non-neutral unwritable Contrast, Contrast driven by a real upstream node, read failure, missing attribute and out-of-range Saturation each prevented dependent Gamma writes.
- Checks recorded actual write calls, not just target attribute defaults.
- Valid Gain and wiring were retained; source-parameter failures and target-dependency failures were reported separately; other materials and candidate target modes were unaffected.
- `read_failed` and `missing_attribute` used local fault injection; other primary cases used real Maya nodes and properties.

**Applicability.** The latest verification covered parameter mapping, actual attribute readback, node networks, SG wiring and issue reporting only. It performed no rendering and does not establish final image or pixel equivalence. The customer scene had no displacement connections, so live-scene displacement conversion is not demonstrated. Historical and current issue counts differ in cause and must not be compared as the same defect.

<a id="cc-results"></a>

## 4. Three-way color chart and synthetic-board results

<a id="cc-chart-errors"></a>

### 4.1 Acceptance and chart errors

**Acceptance: linear RGB per-channel absolute error at most 0.05 (inclusive).** The table lists the largest absolute value among the 72 channel deltas per candidate, judged on unrounded values against Redshift 2027.1.0 `updated` mode. **Measured:**

| Redshift input | Arnold candidate and maximum error | V-Ray candidate and maximum error |
|---|---|---|
| Saturation 0.7, Level 2 | Saturation 0.7, Multiply 2, **0.00580 pass** | Advanced Gain 2, Saturation −0.3, **0.18616 fail** |
| Contrast 0.1 | Contrast 0.2, center 0.5, **0.21662 fail** | Standard Contrast 0.2, **0.21662 fail** |
| Gamma 1.5, Level 1.25 | Gamma 1.5, Multiply 1.25, **0.00316 pass** | Advanced Contrast 1.5, Base 1, Gain = 1.25^1.5, **0.00316 pass** |

Additional measured baselines: target bypass errors were below 0.00005 for both targets. Redshift default CC differed from bypass by up to about 0.00293; the table does not subtract it. Writing only 1.25× brightness in V-Ray and skipping Gamma gives an error of about 0.18556.

<a id="cc-chart-differences"></a>

### 4.2 Where the differences come from

**Measured pixel behavior:** at full desaturation of input (0.125, 0.25, 0.75), Redshift `updated` and Arnold output about 0.75 gray, while V-Ray's midpoint saturation algorithm outputs 0.4375 gray. Redshift contrast 0.1 keeps black and white endpoints yet raises 0.25 gray to about 0.45.

**Inferred explanation:** a fixed-slope straight line cannot satisfy black/white endpoints and that midtone condition at once. The measured error tables above are consistent with different saturation pivots and contrast curves.

**Inferred renderer behavior from samples (not a vendor source-code claim):** in this round's samples, Redshift `updated` first takes the absolute value of the input, then applies Gamma or saturation adjustment, and finally multiplies by Level. The single Gamma combination follows `Level × |x|^(1/Gamma)`. Arnold applies Gamma before the multiplier. V-Ray expresses the same path with Advanced Contrast and Base 1, and writes the V-Ray Gain as `Level**Gamma`. Arnold and V-Ray do not share the same negative-value handling. V-Ray Gamma occupies Advanced Contrast, so it cannot express another contrast operation on the same node at the same time; unrelated power-contrast writes are not enabled.

<a id="cc-synthetic-board"></a>

### 4.3 Synthetic-board inputs and scope basis

The synthetic board tested 30 additional inputs. Values below are maximum absolute channel error; the contrast row uses a refitted straight line (center 0.5, slope about 0.784), other rows use the same combinations as the color-chart test. **Measured:**

| Candidate | Conventional 0–1 (23) | HDR (5) | With negative components (2) |
|---|---:|---:|---:|
| Arnold saturation | 0.00053 | 0.00075 | 0.56016 |
| V-Ray saturation | 0.30016 | 1.05000 | 0.64016 |
| Arnold / V-Ray linear contrast | 0.16896 | 2.81790 | 0.47716 / 0.32047 |
| Arnold Gamma | 0.00043 | 0.00076 | 0.67751 |
| V-Ray Gamma | 0.00043 | 0.00076 | 0.42751 |

**Basis for the configured scope:** Arnold saturation 1.5 had a maximum error of 0.30 on the conventional patches, so only desaturation `S ∈ [0, 1]` is enabled. V-Ray saturation and contrast on both targets continue to report hints. With negative components, even the default CC can change colors, and renderers handle negative values differently; unknown texture pixels are assumed nonnegative and images are not scanned.

<a id="cc-saturation-directions"></a>

### 4.4 Saturation direction boundary: measured versus inferred

The shipped converter intentionally skips non-neutral saturation writes into V-Ray from both Redshift `updated` and Arnold sources, keeps other representable parameters and records WARN issues. The two directions have different evidence levels and must not be conflated:

- **Measured (Redshift `updated` → V-Ray, rendered color chart):** Redshift `updated` uses the RGB maximum as its desaturation pivot, while V-Ray Standard and Advanced use the midpoint of the maximum and minimum. The luminance difference varies per pixel; compensating with a fixed offset raises gray tones. At `Saturation = 0.7`, `Level = 2`, directly writing `S − 1` gave a color-chart MaxAE of about **0.1862** (table value 0.18616). The best measured single-node joint fit was still about **0.1535**. Both exceed the linear-RGB acceptance limit 0.05.
- **Inferred and offline-checked only (Arnold → V-Ray, no chart render):** Arnold and Redshift `updated` both declare `hsv_scale` saturation, so direct conversion into V-Ray can be inferred to produce a similarly pixel-varying brightness difference. Offline planning confirms that at `Saturation = 0.7`, V-Ray `standard` reports `algorithm_mismatch` and `advanced_gain` reports `unsupported_algorithm`, and both skip the saturation write. This direction had no color-chart comparison render; the Redshift → V-Ray numbers above are measured for Redshift only and must not be cited as an Arnold measurement.

<a id="cc-contrast-future"></a>

### 4.5 Future contrast approach (inferred, unverified)

If helper nodes were allowed, a piecewise curve could be tested. For a 0–1 input `x` and contrast `c`, take `t = 2 × min(x, 1 − x)` and compute `z = 0.5 × t / (t + c / (1 − c) × (1 − t))`. Output `z` when `x ≤ 0.5`, otherwise output `1 − z`. For `c = 0.1`, `0.25` and `0.75`, the offline fit error over 84 grayscale samples was at most **0.00054**.

This is an offline mathematical fit only. A helper-node implementation has not been verified, cannot be extrapolated directly to HDR or endpoint parameters, and is not implemented: the current converter inserts no helper nodes. **Unverified proposal, not measured renderer evidence.**

<a id="cc-renderman-cross"></a>

## 5. 24-patch six-direction cross-validation results

### 5.1 Experimented conversion rules

The reference experiment tested one parameter family per link. Controls were scalar conversions using uniform RGB values where the node stores RGB vectors. **Experiment rules (mapping definitions, not converter guarantees):**

| Parameter | Cross-render rule tested |
|---|---|
| `gain` | RenderMan `rgbGain = [g, g, g]` ↔ Arnold `multiply = [g, g, g]` ↔ Redshift `updated` `level = g` ↔ V-Ray `adv_brightness = g` (gain mode) |
| `exposure` | RenderMan `exposure = e` ↔ Arnold `exposure = e` ↔ V-Ray `adv_exposure_mode=1` F-Stops `adv_brightness = e`; unrepresentable on Redshift `updated` |
| `offset` | RenderMan `outputMin = [o, o, o]` / `outputMax = [1+o, 1+o, 1+o]` ↔ Arnold `add = [o, o, o]` ↔ V-Ray `adv_offset = o`; unrepresentable on Redshift `updated` |
| `gamma` | RenderMan gamma `g` ↔ Arnold `gamma = g` ↔ Redshift `updated` `gamma = g`; V-Ray `adv_contrast = g`, `adv_base = 1` (output `x^(1/g)`) |
| `contrast` (RenderMan ↔ V-Ray) | RenderMan power: `C = min(clamp(contrast, -1, 1) × 0.5 + 0.5, 0.999)`, `P = log(1 − C) / F_LOGDOTFIVE`, `F_LOGDOTFIVE = -0.30102999566`; RenderMan → V-Ray: `adv_contrast = 1/P`, `adv_base = contrastPivot`; V-Ray → RenderMan: `P = 1/adv_contrast`, `C = 1 − exp(P × F_LOGDOTFIVE)`, `contrast = 2C − 1`, `contrastPivot = adv_base`. Scope: positive inputs and positive pivot/base; negative-input signed-pivot differences were not mapped |
| `contrast_pivot` | RenderMan `contrastPivot = [p, p, p]` ↔ V-Ray `adv_base = p`; RenderMan ↔ Arnold and RenderMan ↔ Redshift contrast/pivot were rejected negative controls |
| `saturation` | RenderMan `hsv[1] = s` ↔ Arnold `saturation = s` ↔ Redshift `updated` `saturation = s`; rejected for V-Ray midpoint pivot |
| `hue` | RenderMan `hsv[0]` turns ↔ Arnold `hueShift` turns ↔ Redshift `hue` degrees ↔ V-Ray `hue_shift` degrees (`degrees = 360 × turns`) |

### 5.2 Direction matrix and measured scores

**Measured summary:** 42 links in six directions; **34 mapped links passed**, **8 rejected links failed**, **0 unexpected results**. Worst passing score: **0.000737** (RenderMan → V-Ray `contrast_pivot`, 0.00073665). All mapped pass margins are ≤0.000737 MaxAE, far below 0.05. Rejected links are real measured negative controls, not missing data.

Values below are **measured MaxAE** (worst of 72 unrounded channel deltas). ✓ = pass at ≤0.05; ✗ = rejected (>0.05); — = not a tested link or unrepresentable in that pair.

| Parameter | RM → Arnold | Arnold → RM | RM → Redshift | Redshift → RM | RM → V-Ray | V-Ray → RM |
|---|---:|---:|---:|---:|---:|---:|
| `gain` | 0.000176 ✓ | 0.000176 ✓ | 0.000277 ✓ | 0.000277 ✓ | 0.000176 ✓ | 0.000176 ✓ |
| `offset` | 0.000117 ✓ | 0.000117 ✓ | — | — | 0.000117 ✓ | 0.000117 ✓ |
| `gamma` | 0.0000951 ✓ | 0.0000951 ✓ | 0.000210 ✓ | 0.000210 ✓ | 0.0000951 ✓ | 0.0000951 ✓ |
| `contrast` | 0.500000 ✗ | 0.500000 ✗ | 0.684328 ✗ | 0.684328 ✗ | 0.00020182 ✓ | 0.00006774 ✓ |
| `contrast_pivot` | 0.500000 ✗ | 0.500000 ✗ | — | — | 0.00073665 ✓ | 0.00006894 ✓ |
| `saturation` | 0.000117 ✓ | 0.000117 ✓ | 0.00014449 ✓ | 0.00014449 ✓ | 0.098738 ✗ | 0.098738 ✗ |
| `hue` | 0.00023904 ✓ | 0.00023904 ✓ | 0.00007904 ✓ | 0.00007904 ✓ | 0.00023895 ✓ | 0.00023895 ✓ |
| `exposure` | 0.00023437 ✓ | 0.00023437 ✓ | — | — | 0.00023443 ✓ | 0.00023443 ✓ |

Redshift `updated` has a fixed contrast pivot (0.5), so no separate pivot link was tested for RenderMan ↔ Redshift; the contrast link above is rejected. Direction-specific differences visible in the matrix: RenderMan ↔ V-Ray contrast and pivot pass in both directions with different residuals (0.00020182 / 0.00006774 for contrast; 0.00073665 / 0.00006894 for pivot), while the other passing pairs have symmetric residuals.

<a id="cc-renderman-rejected"></a>

### 5.3 Rejected negative controls and reasons

| Pair and parameter | Links | Measured MaxAE | Reason |
|---|---:|---:|---|
| RenderMan ↔ Arnold `contrast` and `contrast_pivot` | 4 (both directions, both parameters) | 0.500000 each | `algorithm_mismatch`: `PxrColorCorrect` uses a per-channel power curve around `contrastPivot`; `aiColorCorrect` uses a linear contrast around `contrastPivot` |
| RenderMan ↔ Redshift `updated` `contrast` | 2 | 0.684328 | `algorithm_mismatch`: power contrast versus Redshift `updated` contrast curve |
| RenderMan ↔ V-Ray `saturation` | 2 | 0.098738 | `algorithm_mismatch`: RenderMan HSV saturation uses V=max pivot; V-Ray saturation uses midpoint pivot |

All eight rejected links were measured failures and matched expected rejection. They are controls that define where the mapping guarantee stops.

<a id="cc-renderman-scope"></a>

### 5.4 Unsupported, out-of-scope and not-measured cases

| Source / target | Parameter | Status | Reason / scope |
|---|---|---|---|
| Redshift ↔ RenderMan | `exposure`, `offset` | Unrepresentable | Redshift `updated` has no exposure-stop or additive-offset parameter (gain/level can represent 2× stops) |
| Any | legacy Redshift modes | Out of scope | Only `updatedMode=true` / `xsiMode=false` was mapped; legacy/default/XSI modes excluded |
| Any | other V-Ray modes | Out of scope | Only V-Ray `lightness_mode=1` advanced gain/F-Stop modes were mapped |
| RenderMan → any | per-channel gain | Not measured | Cross renders used achromatic scalar gain only; per-channel vector gain was validated on RenderMan alone |
| Any ↔ any | negative, HDR or extreme inputs | Not measured | Cross scores use the nonnegative 24-patch synthetic palette only; negative/HDR/extreme inputs were validated for RenderMan alone |
| Any ↔ any | multi-parameter interactions | Not measured | Each cross case varies one parameter family; simultaneous multi-stage equivalence is not claimed |
| Any → RenderMan | independent alpha | Unsupported | `PxrColorCorrect` has no alpha channel/port; alpha capability is false in the registry/model and rejected by the public predict path |

The reference experiment establishes the measured behavior of its isolated controls on the synthetic palette. It does not establish equivalence for arbitrary parameter combinations, signed inputs, masks or independent alpha. The shipped converter guards can be narrower than the reference table: for example saturation is written only for `S ∈ [0, 1]` on `hsv_scale` targets, gamma combinations are restricted to measured values, and several target mappings remain `writable: false` (see the [color correction specification](../reference/COLOR_CORRECTION.md#cc-guards)).

<a id="cc-limits"></a>

## 6. Error limits, applicability and claims not supported

### 6.1 Measured versus inferred or unverified

| Type | Items |
|---|---|
| Measured | Live-scene counts, readbacks, issue counts, hashes and timings; in-place replacement and failure-propagation behavior in real Maya; color-chart and synthetic-board MaxAE values and bypass baselines; Redshift `updated` → V-Ray saturation `S=0.7` / `Level=2` direct MaxAE ~0.1862 and best single-node fit ~0.1535; 24-patch six-direction 42-link matrix, rejected controls, cell residuals and calibration rejection of the initial misaligned atlas; brightness-reference pass counts |
| Inferred from measured samples or offline planning | Redshift `updated` absolute-value/Gamma/saturation/Level order and `Level × |x|^(1/Gamma)` behavior; Arnold Gamma-before-multiplier ordering; V-Ray Advanced Contrast/Base 1 representation and `Level**Gamma` gain; explanation of failed linear contrast and saturation from measured pivot/curve differences; negative-value handling differences; Arnold → V-Ray saturation skip is algorithm inference plus offline planning only, with no color-chart render |
| Unverified or not measured | Helper-node piecewise contrast curve (offline fit only, not implemented); arbitrary multi-parameter combinations; per-channel gain across renderers; negative/HDR/extreme inputs across renderers; masks or independent alpha equivalence in the reference renders; full appearance or pixel equivalence for live-scene conversions |

### 6.2 Applicability and limitations

- **Live scene:** covers parameters, actual attribute readback, node networks, SG wiring and issue reporting only; no rendering, so no final image or pixel equivalence. The customer scene had no displacement connections, so live-scene displacement conversion is not demonstrated. The 2026-12-17 historical round ran before the new CC mappings were complete; the 2026-12-19 retest verified the configuration at baseline `343894c`. Historical and current issue counts differ in cause.
- **Three-way color chart:** acceptance applies only to the measured Redshift 2027.1.0 `updated` mapping combinations. It is not a general renderer range limit and does not reinterpret or supersede other verification results. Inputs with negative components are outside the mapping guarantee; unknown texture pixels are assumed nonnegative and images are not scanned. Inputs beyond the measured Gamma/Level combinations and non-neutral contrast remain report-only. No helper node is inserted.
- **24-patch six-direction cross-validation experiment:** scores are reference-render measurements of isolated controls on 24 nonnegative synthetic ACEScg patches, not end-to-end converter renders of arbitrary materials. They do not prove arbitrary combinations, signed inputs, masks or independent alpha. The shipped converter may reject values that passed the reference control because its configured guards are narrower. RenderMan renders used a local non-commercial (NCR) synthetic research license.
- **Preview renders:** check only the render-output pipeline and are unusable for appearance, lighting or pixel acceptance (Arnold magenta silhouette on black; V-Ray near black).
- **Network mutation:** cross-renderer in-place CC replacement changes the original network and affects unselected materials that share the CC. Save the scene before converting; failed materials roll back their CC edge rewrites and report rollback failures, while earlier successful batch materials remain converted.

<a id="cc-related"></a>

## 7. Related documents

- Home: [English](../../README.md) · [简体中文](../README_zh.md)
- Color correction specification: [English](../reference/COLOR_CORRECTION.md) · [简体中文](../reference/COLOR_CORRECTION_zh.md)
- Conversion reference: [English](../reference/CONVERSION.md) · [简体中文](../reference/CONVERSION_zh.md)
- Configuration reference: [English](../reference/CONFIGURATION.md) · [简体中文](../reference/CONFIGURATION_zh.md)
- Compatibility guide: [English](../guide/COMPATIBILITY.md) · [简体中文](../guide/COMPATIBILITY_zh.md)
