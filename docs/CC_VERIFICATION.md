# Color Correction Conversion Verification

**English** | [简体中文](CC_VERIFICATION_zh.md)

## 1. Scope and Summary

This document records the conditions, methods, results and applicability of the long-lived experiments for color correction (CC) conversion: live-scene material conversion and the three-way color-chart and synthetic-board comparisons.

The live-scene verification covers parameter mapping, actual attribute readback, node networks, shading-group wiring and issue reporting. It performed no rendering and does not establish final image or pixel equivalence. The three-way color-chart acceptance limit is linear RGB per-channel absolute error ≤ **0.05** against the measured Redshift 2027.1.0 `updated` mode. That limit applies to color mappings and does not relax node wiring checks.

## 2. Experimental Conditions

### 2.1 Live-Scene Conversion

- Historical round: 2026-12-17, Maya 2024.
- Latest retest: 2026-12-19, baseline commit `343894c`. Environment: Maya 2024, Python 3.10.8, MtoA 5.5.6.2, Redshift 2027.1.0, V-Ray 7.40.02, lookdevKit 1.0, and OCIO `ACEScg`.
- The client scene was opened read-only. Only `RedshiftMaterial` was converted; eight `RedshiftStandardMaterial` nodes were excluded. The scene contained 203 materials and 53 source CCs. In the latest retest, 49 CCs participated in conversion while the other four served only excluded materials and remained unchanged.
- The original scene and reference files were never saved. The original file and ten references retained matching hashes before and after the historical round; the source scene and all reference files retained matching hashes before and after the latest retest.

### 2.2 Color-Chart and Synthetic-Board Measurement

- Three-way color chart: 24 ACEScg ColorChecker 2014 patches compared with Redshift 2027.1.0 `updated` mode. Acceptance is linear RGB per-channel absolute error ≤ 0.05 (inclusive), judged on unrounded values.
- Synthetic board: 30 additional inputs, consisting of 23 conventional 0–1 samples, five HDR samples and two samples with negative components. The contrast row uses a refitted straight line (center 0.5, slope about 0.784); the other rows use the same candidate combinations as the color-chart test.
- Brightness references: four gain reference groups passed per target. Synthetic reference scenes are 64×64 full-frame flat planes. Only the Arnold synthetic reference scene disconnects the default `defaultArnoldRenderOptions.imagers` connection to disable the default imager/denoise post-processing; V-Ray synthetic scenes are unchanged. Runs require a new empty output directory.
- Full-scene previews are a separate render-output-pipeline check. The converted scene contains only Redshift lights (not converted), and the source scene reports missing external textures; the Arnold preview showed a magenta silhouette on black and the V-Ray preview was near black, so neither is usable for appearance, lighting or pixel acceptance.

## 3. Methods

### 3.1 Live-Scene Conversion

Each target started separately in its own process from the original scene. The scene was opened read-only, never saved, and reference files were not modified. Both rounds performed no rendering. The latest retest used baseline commit `343894c`; the historical round ran before the new CC mappings were complete.

CC in-place replacement, shared CC, serial CC and constant-input cases were verified in separate synthetic real-Maya scenes. Cross-stage failure propagation was verified with six primary and eight supplemental cases. The checks recorded actual write calls rather than relying solely on target attribute defaults. `read_failed` and `missing_attribute` used local fault injection; the other primary cases used real Maya nodes and properties.

### 3.2 Three-Way Color Chart

For each of the 24 patches, the mean linear EXR RGB over the central area was taken. The largest absolute channel difference among the 72 channel deltas against Redshift 2027.1.0 `updated` mode was compared with the 0.05 acceptance limit. The target bypass error and Redshift default CC deviation from bypass were measured separately; no baseline subtraction was applied.

### 3.3 Synthetic Board

The 30 extra inputs were used to determine where the mapping guarantees stop. The contrast row was refitted with a straight line through center 0.5 and slope about 0.784. The brightness reference scenes checked bypass, gain 2, gain 1.25 and gain 0.1; the full color-chart and synthetic-board numbers are in Section 5.

## 4. Live-Scene Conversion Results

<a id="cc-live-verification"></a>

### 4.1 Historical Live-Scene Verification (2026-12-17)

The two targets each started from the original scene, and the original file plus ten references kept their hashes. Only `RedshiftMaterial` was tested; eight `RedshiftStandardMaterial` nodes were excluded.

| Check | Arnold aiOpenPBRSurface | V-Ray VRayMtl |
|---|---:|---:|
| Materials and SG wiring succeeded | 203/203 | 203/203 |
| CC effective-multiplier readback correct | 49/49 | 49/49 |
| Conversion failures | 0 | 0 |
| Materials with hints | 46 | 41 |

A total of 53 source CCs were identified, and 49 were used in this round. All 49 former Arnold gain mis-mappings and all 37 former V-Ray brightness overflow issues were resolved. These results verify parameters and connections, not overall image appearance.

At that time 38 materials involved parameters not yet converted: 36 saturation, one contrast and one gamma. Those new mappings had not yet been retested in the live scene in that round; see 4.2 for the 2026-12-19 latest retest.

Alpha Is Luminance was enabled in memory on nine shared file nodes across eight materials for Arnold and on three nodes across three materials for V-Ray. Sharing those textures can affect other connections using them.

Four gain reference groups passed per target. The synthetic and preview conditions are described in Sections 2.2 and 3.3. The full-scene previews showed magenta in Arnold and near-black output in V-Ray, so appearance acceptance failed.

<a id="cc-live-verification-current"></a>

### 4.2 Latest Live-Scene Retest (2026-12-19)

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

### 4.3 In-Place CC Replacement and Cross-Stage Failure Propagation

**CC in-place replacement.** Conversion preserved old CC nodes; target CCs took over upstream inputs and redirected downstream connections; the `layeredTexture` intermediate node stayed in place without cloning. Each target converted one actual participating `outColorR` component path correctly; the scene's other `outColorR` path belonged only to an excluded material and remained unchanged. No CC compensation or helper nodes were added. Shared CC, serial CC, and constant-input cases were verified in separate synthetic real-Maya scenes.

**Cross-stage failure propagation.** The targeted verification contained six primary cases and eight supplemental cases. Neutral Contrast allowed Gamma to be written. Non-neutral unwritable Contrast, Contrast driven by a real upstream node, read failure, missing attribute, and out-of-range Saturation all correctly prevented dependent Gamma writes. The checks recorded actual write calls rather than relying solely on target attribute defaults. Valid Gain and wiring were retained, source-parameter failures and target dependency failures were reported separately, and other materials and candidate target modes were unaffected. `read_failed` and `missing_attribute` used local fault injection; the other primary cases used real Maya nodes and properties.

The latest verification covered parameter mapping, actual attribute readback, node networks, SG wiring, and issue reporting. It did not perform rendering and does not establish final image or pixel equivalence. The customer scene had no displacement connections, so this does not demonstrate live-scene displacement conversion. The historical color-chart acceptance limit remains linear RGB per-channel absolute error ≤ 0.05; these latest results do not reinterpret or supersede the historical color-chart results in Section 5.

<a id="cc-results"></a>

## 5. Three-Way Color-Chart Results

### 5.1 Acceptance and Chart Errors

**Acceptance: linear RGB per-channel absolute error at most 0.05 (inclusive).** For each of the 24 ACEScg ColorChecker 2014 patches, take the mean linear EXR RGB over the central area and compare channel by channel with Redshift 2027.1.0 `updated` mode. The table below lists the largest absolute value among the 72 deltas, judged on unrounded values. This limit applies to color mapping and does not relax node wiring checks.

| Redshift input | Arnold candidate and maximum error | V-Ray candidate and maximum error |
|---|---|---|
| Saturation 0.7, Level 2 | Saturation 0.7, Multiply 2, **0.00580 pass** | Advanced Gain 2, Saturation −0.3, **0.18616 fail** |
| Contrast 0.1 | Contrast 0.2, center 0.5, **0.21662 fail** | Standard Contrast 0.2, **0.21662 fail** |
| Gamma 1.5, Level 1.25 | Gamma 1.5, Multiply 1.25, **0.00316 pass** | Advanced Contrast 1.5, Base 1, Gain = 1.25^1.5, **0.00316 pass** |

The target bypass errors were below 0.00005 for both targets. Redshift default CC also differed from bypass by up to about 0.00293; the table does not subtract it. Writing only 1.25× brightness in V-Ray and skipping Gamma gives an error of about 0.18556.

### 5.2 Where the Differences Come From

At full desaturation of input (0.125, 0.25, 0.75), Redshift and Arnold output about 0.75 gray, while V-Ray's midpoint algorithm outputs 0.4375 gray. Redshift contrast 0.1 keeps the black and white endpoints yet raises 0.25 gray to about 0.45. A straight line with a fixed slope cannot satisfy these conditions at once.

### 5.3 Synthetic-Board Inputs

The synthetic board additionally tested 30 inputs. The table still reports maximum absolute channel error. The contrast row uses a refitted straight line (center 0.5, slope about 0.784); the other rows use the same combinations as the color-chart test.

| Candidate | Conventional 0–1 (23) | HDR (5) | With negative components (2) |
|---|---:|---:|---:|
| Arnold saturation | 0.00053 | 0.00075 | 0.56016 |
| V-Ray saturation | 0.30016 | 1.05000 | 0.64016 |
| Arnold / V-Ray linear contrast | 0.16896 | 2.81790 | 0.47716 / 0.32047 |
| Arnold Gamma | 0.00043 | 0.00076 | 0.67751 |
| V-Ray Gamma | 0.00043 | 0.00076 | 0.42751 |

**Basis for the scope.** Arnold saturation 1.5 had a maximum error of 0.30 on the conventional patches, so only desaturation `S ∈ [0, 1]` is enabled. V-Ray saturation and contrast on both targets continue to report hints. With negative components, even the default CC can change colors, and the renderers handle negative values differently; unknown texture pixels are assumed nonnegative and images are not scanned.

**Why these limits exist.** In this round's samples, Redshift `updated` mode first takes the absolute value of the input, then applies Gamma or saturation adjustment, and finally multiplies by Level. The single Gamma combination follows `Level × |x|^(1/Gamma)`. Arnold applies Gamma before the multiplier, while V-Ray expresses the same path with Advanced Contrast and Base 1, and writes the V-Ray Gain as `Level**Gamma`. Arnold and V-Ray do not share the same negative-value handling. V-Ray Gamma occupies Advanced Contrast, so it cannot express another contrast operation at the same time, and unrelated power-contrast writes are not enabled.

**Future contrast approach.** If helper nodes were allowed, a piecewise curve could be tested. For a 0–1 input x and contrast c, take `t = 2 × min(x, 1 − x)` and compute `z = 0.5 × t / (t + c / (1 − c) × (1 − t))`. Output z when x ≤ 0.5, otherwise output 1 − z. For c = 0.1, 0.25 and 0.75, the fit error over 84 grayscale samples was at most 0.00054. A helper-node implementation has not been verified and cannot be extrapolated directly to HDR or endpoint parameters. The current implementation does not insert helper nodes.

## 6. Applicability and Limitations

- Live-scene verification covers parameters, actual attribute readback, node networks, SG wiring and issue reporting only. It performed no rendering and does not establish final image or pixel equivalence.
- The customer scene had no displacement connections, so live-scene displacement conversion is not demonstrated.
- The 2026-12-17 historical round ran before the new CC mappings were complete; the 2026-12-19 retest verifies the then-current configuration at baseline commit `343894c`. Historical and current issue counts differ in cause and must not be compared as the same defect.
- Color-chart acceptance applies only to the measured Redshift 2027.1.0 `updated` mapping combinations. It is not a general renderer range limit and does not reinterpret or supersede other verification results.
- Negative-component inputs are outside the mapping guarantee. Unknown texture pixels are assumed nonnegative; images are not read or scanned.
- Inputs beyond the measured Gamma/Level combinations and non-neutral contrast remain report-only; the contrast piecewise curve is an unverified future option and no helper node is inserted.
- Preview renders check only the render output pipeline and are not usable for appearance, lighting or pixel acceptance.

## 7. Related Documents

- Conversion specification: [English](CONVERSION_SPEC.md) · [简体中文](CONVERSION_SPEC_zh.md); CC chapter: [English](CONVERSION_SPEC.md#cc) · [简体中文](CONVERSION_SPEC_zh.md#cc)
- Configuration authoring guide: [English](CONFIG_GUIDE.md) · [简体中文](CONFIG_GUIDE_zh.md); CC node configuration: [English](CONFIG_GUIDE.md#cc-node-config) · [简体中文](CONFIG_GUIDE_zh.md#cc-node-config)
- Automated tests and manual checklist: see `tests/README.md` in the source repository and the Development section of the [main README](../README.md#development)
- Storefronts conversion test report: [English](TEST_REPORT_KB3D.md) · [简体中文](TEST_REPORT_KB3D_zh.md)
