# Color Correction Conversion Specification

**English** | [简体中文](COLOR_CORRECTION_zh.md)

<a id="cc"></a>

## Overview

Color correction (CC) is a utility-node chain placed upstream of a material attribute. Conversion translates the source chain into common parameters, creates the target renderer's CC node, writes and verifies representable parameters, and rewires the network in place. It is not a raw attribute copy: units, encodings, algorithm families, output roles and parameter guards differ by node.

```text
source CC chain -> source mode -> decode common parameters and guards
-> target mode selection -> create target CC / write mode and parameters
-> transfer input -> redirect downstream edges / disconnect old links -> wire target material
```

The conversion is config-driven. Renderer names, node types, attribute names, modes, encodings, algorithms, guards and output roles come from `config/colorCorrection/` and `config/renderers.json`; Python does not hard-code them. Adding a node under an existing renderer normally requires only a `<node_type>.json` file; a new CC codec or algorithm still requires code and tests. Authoring fields and validation are in the [configuration reference](CONFIGURATION.md#cc-node-config).

> **Save the scene before converting.** Cross-renderer CC replacement rewrites the original network in place and can affect unselected materials that share the same CC. Same-renderer conversion leaves the existing CC chain unchanged.

<a id="cc-nodes"></a>

## Node configurations, modes and I/O

Each renderer has one node configuration with `default_target: true`; it is the conversion target and the default CC used by the Builder. Source recognition uses the loaded node type of any configured CC node.

| Node (renderer) | Node type | Plugin | Input | Main output | Configured `output_roles` | Input mask | Recognized source modes | `target_modes` (in order) |
|---|---|---|---|---|---|---|---|---|
| Maya | `colorCorrect` | `lookdevKit` | `inColor` | `outColor` | red `outColorR`, green `outColorG`, blue `outColorB`, alpha `outAlpha` | — | `default` | `default` (all mappings report-only) |
| Arnold | `aiColorCorrect` | `mtoa` | `input` | `outColor` | red `outColorR`, green `outColorG`, blue `outColorB`, alpha `outAlpha` | — | `default` | `default` |
| Redshift | `RedshiftColorCorrection` | `redshift4maya` | `input` | `outColor` | red `outColorR`, green `outColorG`, blue `outColorB` (no alpha) | — | `default`, `updated` | `default` only |
| V-Ray | `VRayColorCorrection` | `vrayformaya` | `texture_map` | `outColor` | red `outColorR`, green `outColorG`, blue `outColorB`, alpha `outAlpha` | — | `standard`, `advanced_gain`, `advanced_fstops`, `advanced_printer` (unsupported) | `advanced_gain`, `standard` |
| RenderMan | `PxrColorCorrect` | `RenderMan_for_Maya` | `inputRGB` | `resultRGB` | red `resultR`, green `resultG`, blue `resultB` (no alpha) | `inputMask` | `default` | `default` |

Mode recognition is exact matching of every `when` condition; the converter never guesses a default. Source-mode matching and target-mode selection are separate: a mode omitted from `target_modes` can still be decoded as a source mode.

| Node | Mode | `when` conditions | As source | In `target_modes` |
|---|---|---|---|---|
| Maya, Arnold, RenderMan | `default` | none | yes | yes |
| Redshift | `default` | `xsiMode=false`, `updatedMode=false` | yes | yes (only mode) |
| Redshift | `updated` | `xsiMode=false`, `updatedMode=true` | yes | no |
| V-Ray | `standard` | `lightness_mode=0` | yes | yes (second choice) |
| V-Ray | `advanced_gain` | `lightness_mode=1`, `adv_exposure_mode=0` | yes | yes (first choice) |
| V-Ray | `advanced_fstops` | `lightness_mode=1`, `adv_exposure_mode=1` | yes | no |
| V-Ray | `advanced_printer` | `lightness_mode=1`, `adv_exposure_mode=2` | no: `unsupported_reason` -> `unsupported_mode` WARN | no |

Switch conditions on Redshift `xsiMode=true` match no mode (`no_mode_match`). Missing, driven, unreadable, unmatched, ambiguous or unsupported source modes report WARN `issues` (`switch_missing`, `switch_driven`, `switch_read_failed`, `no_mode_match`, `ambiguous_mode`, `unsupported_mode`), derive no source parameters, and still continue to target-mode selection and target CC wiring. Target-mode configuration or switch failure is critical; see [failure classification](#cc-failure).

<a id="cc-parameters"></a>

## Common parameters

| Common parameter | Meaning | Type | Neutral value | Duplicate mappings |
|---|---|---|---|---|
| `gain` | RGB brightness multiplier | RGB | `(1, 1, 1)` | multiplied |
| `offset` | RGB additive offset | RGB | `(0, 0, 0)` | added |
| `gamma` | Gamma/tone curve exponent | float | `1` | single value only |
| `contrast` | Contrast curve amount | float | `1` | single value only |
| `contrast_pivot` | Gray level held fixed by contrast | float | none (`null`) | single value only |
| `saturation` | Saturation multiplier | float | `1` | single value only |
| `hue` | Hue rotation in degrees | float | `0` | single value only |

Neutral parameters are omitted from writes and logged only at DEBUG. Duplicate `gain` / `offset` mappings combine; other parameters reject duplicate mappings at configuration validation. `contrast` and `contrast_pivot` are evaluated as one unit only when contrast is non-neutral; an isolated pivot is ignored. Runtime comparison uses float32 tolerance `1e-6`; range boundaries use `1e-9` representation tolerance.

<a id="cc-gain"></a>

### Gain

| Node / mode | Native attribute and encoding | Semantics | Guards and write policy |
|---|---|---|---|
| Maya `default` | `valGain`, `broadcast_float`, range `[0, ∞)` | scalar broadcast to RGB | `writable: false`: non-neutral value reports `not_writable`, never written |
| Arnold `default` | `multiply`, `identity_rgb`; `exposure`, `pow2_stops` | duplicate contributions multiply: `gain = multiply × 2^exposure` | both writable, no `range` / `accepts`; target writes the chosen path and resets the other exact gain path to its raw neutral (`multiply=(1,1,1)` or `exposure=0`) |
| Redshift `default` | `level`, `broadcast_float` | scalar broadcast to RGB | writable, no `range` / `accepts`; negative `Level` is not rejected by this configuration (a target range or Maya bound may reject the write later) |
| Redshift `updated` | `level`, `broadcast_float` | scalar broadcast to RGB | writable; `accepts.range: [0, ∞)` rejects negative `Level` as `out_of_scope` |
| V-Ray `standard` | no mapping | — | non-neutral gain reports `not_mapped`; source `requires` may use the contract neutral `1` |
| V-Ray `advanced_gain` | `adv_brightness`, `broadcast_float`, range `[-10, 10]` | scalar broadcast to RGB | writable; native raw range checked on encoding and readback |
| V-Ray `advanced_fstops` | `adv_brightness`, `pow2_stops`, range `[-10, 10]` | exposure stops: `gain = 2^stops`; encoding requires uniform gain > 0 | source-side decoding only (mode is not a target); writable |
| RenderMan `default` | `rgbGain`, `uniform_rgb`, `accepts.range: [0, ∞)`; `exposure`, `pow2_stops` | duplicate contributions multiply: `gain = rgbGain × 2^exposure` | both writable; target writes the chosen path and resets the other exact gain path to neutral; non-uniform or negative values fail guards |

<a id="cc-offset"></a>

### Offset

| Node / mode | Native attribute and encoding | Guards and write policy |
|---|---|---|
| Maya `default` | `colOffset`, `identity_rgb` | `writable: false` (`not_writable` WARN on non-neutral values) |
| Arnold `default` | `add`, `identity_rgb` | writable, no `range` / `accepts` |
| Redshift `default` / `updated` | no mapping | target reports `not_mapped`; source mode has no offset parameter |
| V-Ray `standard` | `brightness`, `broadcast_float`, range `[-1, 1]` | writable |
| V-Ray `advanced_gain`, `advanced_fstops` | `adv_offset`, `broadcast_float`, range `[-2, 2]` | writable; `advanced_fstops` is source-only as a mode |
| V-Ray `advanced_printer` | no mapping (unsupported mode) | — |
| RenderMan `default` | `outputMin`, `uniform_rgb`, `accepts.range: [0, ∞)`; derived `outputMax` via `shift_rgb` with value `1.0` | writable; requires uniform nonnegative scalar offset. On source read, the linked `outputMax` attribute must exist, be readable and equal `outputMin + 1` within tolerance, otherwise `offset` fails with WARN and is unavailable. Target writes both `outputMin` and `outputMax = outputMin + 1` |

<a id="cc-gamma"></a>

### Gamma

Gamma values must be strictly positive; non-positive values report `gamma_non_positive` during normalization/decoding/encoding.

| Node / mode | Native attribute and encoding | Guards and write policy |
|---|---|---|
| Maya `default` | no mapping | — |
| Arnold `default` | `gamma`, `identity_float`, range `[0, ∞)` | writable; `accepts.values: [1.5, 2.0]`, `accepts.requires`: `gain ∈ {1.0, 1.25, 2.0}`, `saturation = 1.0`, `offset = 0.0`, `contrast = 1.0`, `hue = 0.0`; other values report `out_of_scope` or `unsupported_combination` |
| Redshift `default` | `gamma`, `identity_float`, range `[0, 100]` | `writable: false` (`not_writable` WARN on non-neutral values) |
| Redshift `updated` | `gamma`, `identity_float`, range `[0, 100]` | writable; `accepts.values: [1.5, 2.0]`, `accepts.requires.gain: [1.0, 1.25, 2.0]` |
| V-Ray `advanced_gain` | `adv_contrast`, `identity_float`, range `[0.01, ∞)`, `target_only: true` | never read as a source gamma. Target writes the derived group: `adv_contrast = gamma`, `adv_base = 1.0`, `adv_brightness = gain ** gamma`. Guards: `accepts.values: [1.5, 2.0]`, `accepts.requires`: `gain ∈ {1.0, 1.25, 2.0}`, `offset = 0.0`. It shares `adv_contrast` with the contrast mapping |
| V-Ray `standard`, `advanced_fstops` | no mapping | — |
| RenderMan `default` | `gamma`, `uniform_rgb_float`, range `[0, ∞)` | writable; requires equal RGB components (a uniform scalar control, not a free RGB curve); no additional `accepts` value/combination guard; any positive uniform gamma is accepted by this node |

The V-Ray `advanced_gain` gamma group and contrast path both occupy `adv_contrast`: the contrast mapping requires neutral `gamma = 1.0`, and a guarded gamma write consumes gain through derived `adv_brightness` instead of a separate direct gain write. Both operations are not representable simultaneously on one target node.

<a id="cc-contrast"></a>

### Contrast and contrast pivot

| Node / mode | Native contrast attribute and encoding | Pivot | Algorithm | Guards and write policy |
|---|---|---|---|---|
| Maya `default` | no mapping | — | — | — |
| Arnold `default` | `contrast`, `identity_float` | `contrastPivot`, `identity_float` | `linear` | both writable; no `range` / `accepts`; target linear contrast requires pivot equality with the source pivot (writable dynamic pivot) |
| Redshift `default` / `updated` | `contrast`, `scale2_float`, range `[0, 1]` | fixed `0.5` | `linear` | `writable: false` in both modes (detection/report only) |
| V-Ray `standard` | `contrast`, `identity_float`, range `[0, 2]` | fixed `0.5` | `linear` | writable; source pivot is fixed `0.5`; a source pivot different from `0.5` reports `pivot_mismatch` against this target |
| V-Ray `advanced_gain` | `adv_contrast`, `power_contrast_float`, range `[0.01, ∞)` | derived `adv_base` via `parameter_copy` from `contrast_pivot` | `power` | writable; `accepts.range: [0.01, ∞)`, `accepts.requires.gamma: [1.0]`; source pivot is read and range-checked from linked `adv_base`, must be positive; target writes `adv_contrast` and derived `adv_base = contrast_pivot` |
| V-Ray `advanced_fstops` | `adv_contrast`, `identity_float`, range `[0.01, ∞)` | none | `power` | `writable: false`; source-only mode |
| RenderMan `default` | `contrast`, `power_contrast_rgb`, range `[-1, 1]` | `contrastPivot`, `uniform_rgb_float` | `power` | both writable; contrast `accepts.range: [0.01, ∞)` on the decoded common scale; pivot must be equal RGB components and strictly positive; no separate `range` / `accepts` on pivot |

**Normalized power curve.** Dedicated `power_contrast_rgb` / `power_contrast_float` mappings with algorithm `power` are exact and writable when `writable` is true and all guards pass. Raw RenderMan contrast `raw` is decoded to the common contrast scale with `F_LOG_HALF = -0.30102999566`: raw `0` is an explicit identity branch returning `1.0`; otherwise `raw` is clamped to `[-1, 1]`, `C = min(raw × 0.5 + 0.5, 0.999)`, `P = ln(1 - C) / F_LOG_HALF`, and the common scale is `1 / P`; `C <= 0` or non-positive/non-finite power reports `out_of_scope`. Encoding inverts it: `P = 1 / scale`, `C = 1 - exp(P × F_LOG_HALF)`, `raw = 2 × C - 1`; `scale = 1` is neutral and encodes to approximately `-0.480111`. V-Ray `power_contrast_float` uses the common scale directly as `adv_contrast`. Legacy generic `power` mappings without a normalized power-curve encoding stay `approximate_rule` and detection-only. No helper or compensation node is inserted for contrast.

**Algorithm and pivot rules.**

- Source and target algorithm families must match and be known. Source `unknown` is `algorithm_mismatch`; target `unknown` is `unsupported_algorithm`; different families are `algorithm_mismatch`.
- Linear contrast is writable only when source and target are both linear and the pivot matches: a target `fixed_pivot` must equal the source common pivot (`pivot_mismatch`), or a writable target pivot mapping receives it. Linear contrast with neither `fixed_pivot` nor a pivot mapping is invalid configuration; a dynamic pivot needs the `contrast_pivot` mapping.
- A neutral contrast does not read, validate or write its pivot. For non-neutral contrast, a failed dynamic source pivot (missing, driven, unreadable, non-positive, mismatched linked attribute) blocks contrast; a target pivot guard failure reports the pivot and blocks contrast. A contrast guard failure also removes its associated pivot so no orphaned pivot is written. A `fixed_pivot` uses the declared constant and does not require or validate a dynamic pivot mapping.
- Redshift contrast is detection-only in both modes because its measured fixed-slope linear curve cannot reproduce the measured Redshift `updated` endpoints and midtones at once; see the [verification report](../verification/COLOR_CORRECTION.md#cc-results). Redshift source contrast therefore reports `not_writable` when non-neutral and never enters common parameters.

<a id="cc-saturation"></a>

### Saturation

The common saturation neutral value is `1`. Encodings with `+1` offset store `raw = common - 1` (for example, raw `0` is neutral).

| Node / mode | Native attribute and encoding | Algorithm | Guards and write policy |
|---|---|---|---|
| Maya `default` | `satGain`, `identity_float`, range `[0, ∞)` | `unknown` | `writable: false` (`not_writable`) |
| Arnold `default` | `saturation`, `identity_float`, range `[0, ∞)` | `hsv_scale` | writable; `accepts.range: [0, 1]`; `S > 1` and `S < 0` report `out_of_scope` |
| Redshift `default` | `saturation`, `identity_float`, range `[0, 65536]` | `hsv_scale` | `writable: false` (`not_writable`) |
| Redshift `updated` | `saturation`, `identity_float`, range `[0, 65536]` | `hsv_scale` | source writable with `accepts.range: [0, 1]`; target Redshift uses only `default` mode, whose saturation is `writable: false`, so saturation is never written into a Redshift target |
| V-Ray `standard` | `saturation`, `plus_one_float`, range `[-1, 1]` | `midpoint_scale` | target writable in configuration, but algorithm family must match a source `midpoint_scale`; shipped other-renderer sources use `hsv_scale` or `unknown`, so cross-renderer saturation reports `algorithm_mismatch` or `unsupported_algorithm` |
| V-Ray `advanced_gain`, `advanced_fstops` | `saturation`, `plus_one_float`, range `[-1, 1]` | `unknown` | `writable: false` (`not_writable`) |
| RenderMan `default` | `hsv` component 1, `hsv_saturation` | `hsv_scale` | writable; `accepts.range: [0, 1]`; the `hsv` vector value component (component 2) must be neutral `1.0`; non-uniform value reports `out_of_scope` and non-neutral component 2 is rejected during decode |

`hsv_saturation` decodes component 1 and encodes `(hue_turns = 0, saturation S, value = 1)`. When hue and saturation both target RenderMan `hsv`, the component writes merge into one `(hue_turns, S, 1.0)` vector write.

**Saturation direction policy and evidence.** Non-neutral saturation is intentionally not written into V-Ray from either Redshift `updated` or Arnold sources; other representable parameters and wiring are retained with a WARN issue. The two skipped directions have different evidence levels. The Redshift `updated` → V-Ray skip is backed by rendered color-chart measurements: at `Saturation = 0.7`, `Level = 2`, directly writing `S − 1` had MaxAE about 0.1862 and the best measured single-node joint fit was still about 0.1535, both above 0.05. The Arnold → V-Ray skip is based on algorithm inference and offline planning only (both sources declare `hsv_scale`; V-Ray `standard` reports `algorithm_mismatch` and `advanced_gain` reports `unsupported_algorithm`); no Arnold → V-Ray color-chart render exists, so the Redshift figures must not be cited as Arnold measurements. See the [verification report](../verification/COLOR_CORRECTION.md#cc-saturation-directions).

<a id="cc-hue"></a>

### Hue

Classic `hue_degrees` decodes `degrees = (raw - center) × 360 / period`; encoding computes `raw = center + degrees × period / 360`, adds/subtracts whole target periods to stay inside the hard `range`, and chooses the representative nearest to `center`. With no range it keeps the converted value; if no representative fits, encoding reports `hue_unreachable` and does not write.

| Node / mode | Native attribute | Encoding | `period` (raw units per turn) | `center` | Hard range | Algorithm | Write policy |
|---|---|---|---|---|---|---|---|
| Maya `default` | `hueShift` | `hue_degrees` | 360 | 0 | `[0, ∞)` | `unknown` | `writable: false` (`not_writable`; range has no finite hard maximum) |
| Arnold `default` | `hueShift` | `hue_degrees` | 1 | 0 | none | `hsv_rotation` | writable, no range |
| Redshift `default` / `updated` | `hue` | `hue_degrees` | 360 | 0 | `[0, 360]` | `hsv_rotation` | `writable: false` |
| V-Ray `standard` | `hue_shift` | `hue_degrees` | 360 | 0 | `[-180, 180]` | `hsv_rotation` | writable |
| V-Ray `advanced_gain`, `advanced_fstops` | `hue_shift` | `hue_degrees` | 360 | 0 | `[-180, 180]` | `hsv_rotation` | `writable: false` |
| RenderMan `default` | `hsv` component 0 | `hsv_hue_turns` | turns (raw = degrees / 360) | 0 turns | none on component | `hsv_rotation` | writable; requires vector value component `1.0` |

Examples: common `hue = 90°` encodes to Arnold `hueShift = 0.25`, V-Ray `hue_shift = 90`, RenderMan `hsv[0] = 0.25`. `hue = 270°` encodes to Arnold `0.75`, V-Ray `-90` (nearest representative inside `[-180, 180]`), RenderMan `0.75`. Algorithm `hsv_rotation` must match; unknown or mismatched families report `unsupported_algorithm` / `algorithm_mismatch`.

<a id="cc-guards"></a>

## Guards, availability and write policy

Three different limits must not be confused:

- Native `range` constrains the raw attribute value on encoding, readback and target range verification; Config Validation also checks it against Maya's hard attribute bounds. Source reads rely on `accepts` and value decoding rather than a raw-range precheck.
- `accepts` guards the decoded common value and combinations: `range` (`out_of_scope`), `values` (`out_of_scope`), `requires` (`unsupported_combination`). It is evaluated on source parameters during decoding and again on target candidate mappings during planning.
- `writable: false` marks a mapping detection/report-only: non-neutral source values report `not_writable` and do not enter common parameters; targets never write that mapping. `algorithm: unknown` reports `unsupported_algorithm`; legacy generic `power` reports `approximate_rule`. Dedicated normalized power encodings are exact when writable and guarded.

`accepts` alone is not the whole support boundary. Conversion also requires known, equal algorithm families, a representable target mode, range-checkable encoding, valid linked `derived` attributes and usable output roles.

<a id="cc-parameter-availability"></a>

### Parameter availability for `accepts.requires`

Source decoding returns both usable common parameters and an unavailable-parameter set. A failed parameter is never reinterpreted as neutral during target planning; candidate target modes are evaluated independently from the same unavailable set so failures do not leak between modes.

| Parameter state at source | `requires` dependency result |
|---|---|
| Explicitly neutral | Contract neutral value is used |
| Not declared by the source mode, with a contract neutral | Contract neutral fallback is allowed |
| Missing and without a neutral value (for example `contrast_pivot`) | Dependency not satisfied |
| Declared attribute missing (`missing_attribute`) | Unavailable |
| Read failed (`read_failed`) | Unavailable |
| Attribute driven by upstream node (`driven`) | Unavailable |
| Non-neutral on `writable: false` mapping (`not_writable`) | Unavailable |
| Rejected by an `accepts` guard (`out_of_scope` / `unsupported_combination`) | Unavailable |
| Other explicit decode/mapping failure (shape, non-finite, `gamma_non_positive`, etc.) | Unavailable |
| Linked derived source missing, driven, unreadable or inconsistent (`shift_rgb` / `parameter_copy`) | Owning parameter reports WARN and is unavailable |

When duplicate `gain` or `offset` mappings have several source attributes and only some contributions fail, valid contributions still combine and the merged value remains writable, but the parameter is marked unavailable so a dependent `requires` check reports `unsupported_combination`. Explicit failures propagate through `requires`; evaluation is order-independent and each failed parameter is reported once per material and target.

<a id="cc-planning"></a>

## Target mode selection and write order

1. Evaluate each mode listed in `target_modes` against the same decoded common parameters and unavailable set. A mode is **full** when every required common parameter is supported (`contrast_pivot` is required only when `contrast` is present). Prefer the first full mode in `target_modes`; otherwise choose the mode supporting the most parameters, keeping the earlier mode on ties. Parameter failures are removed from that mode's supported set, block dependent `requires` checks and affect the count; failures do not leak to other candidates. Issues returned to the material are those of the selected mode.
2. Missing target mode configuration or no target mode raises `mode_configuration_failed` (critical). No target mode is guessed.
3. Create the target CC node, named `{source_CC_name}_{renderer_short}` using the renderer `short_name` from `config/renderers.json` (for example `cc_test_color_rs`, `CC_sofa_sss_ai`; RenderMan uses `rm`). Creation failure is `node_create_failed` (critical).
4. Write mode switches in `when` order, read each back and verify the resulting values match the selected mode. Any write/readback/verification failure is `mode_switch_failed` or `mode_verify_failed` (critical).
5. Write representable non-neutral parameters in mode `params` order. When one common parameter has several exact mappings, write every other path to its raw neutral value first, then write the selected path. Attributes emitted by another mapping's `derived` rules are not written twice: a direct mapping whose attribute is supplied by a selected derived rule is skipped. Vector component encodings on the same native vector (`hsv_hue_turns`, `hsv_saturation`) merge into one vector write.
6. `derived` rules (`constant`, `power`, `shift_rgb`, `parameter_copy`) are encoded and written with their owner mapping. Each write is read back with float32 tolerance and checked against the declared range. Ordinary failures report WARN issues (`write_failed`, `readback_failed`, `readback_mismatch`, `readback_out_of_range`) and keep other parameters and wiring. A locked `constant` write may continue only when the attribute is undriven and normal readback matches the expected value.
7. A failure in a linked derived-parameter group triggers recovery instead of silently keeping a partial inconsistent group. Recovery restores the primary mapping to its raw neutral value, restores linked constants/bases/shifted values and restores a plain writable mapping for a base parameter (for example V-Ray `advanced_gain` gamma failure restores plain brightness for gain). Confirmed recovery logs INFO and keeps the WARN and usable wiring; if recovery cannot be built, written, read back or range-checked, report critical `recovery_failed`, fail the material, roll back its CC edges and block the SG commit.
8. Stage and verify the target CC input: connected upstream input or copied constant RGB; see [input, outputs, masks and alpha](#cc-io-mask-alpha).
9. Redirect all downstream signal plugs of every replaced source CC to the corresponding target output role, then disconnect the old CC input links; retained intermediate nodes stay in place.
10. Wire the target material channel to the final target output plug. Only after material conversion and shading-engine commit succeed does the material transaction commit; otherwise CC edges are rolled back (see [transactions](#cc-transactions)).

<a id="cc-io-mask-alpha"></a>

## Input, outputs, masks and alpha

**Source and target input.** A CC configuration declares one RGB `input`. Source input discovery queries incoming connections only (`get_cc_input_plug`):

- Query exception -> critical `input_query_failed`.
- Upstream connected -> the target CC takes that upstream plug. If the upstream plug is another replaced CC, it is first remapped to that CC's target output role. Target connection uses the shared smart connection (`smart_connect`); failure is critical `input_connect_failed`.
- No upstream connection -> read the source constant input RGB (including black and Maya nested getAttr shapes); read failure is critical `input_read_failed`. Write the same RGB to the target CC input, read back and compare with float32 tolerance; write failure is `input_write_failed`, readback failure/mismatch is `input_verify_failed`, both critical. The constant is never guessed or left unverified.

Critical input failures happen before target wires or edges are rewritten; the material fails and any earlier changes from that material roll back.

**Output roles and alpha.** `output` is the main RGB output plug (`role = rgb`). Optional `output_roles` maps `red`, `green`, `blue` and `alpha` to distinct component attributes (they cannot reuse each other or `output`). Role resolution never infers a channel from values:

- Main `output` maps to the target main `output` (`outColor` -> `resultRGB`, etc.).
- A configured role maps to the target role attribute: `outColorR` -> `resultR`, `outAlpha` -> `outAlpha` where present.
- Exact output plugs, nested component plugs such as `outColor.outColorR`, shared downstream edges, intermediate nodes, unselected consumers, chained CC inputs and the final material plug are all resolved by role before any target CC node is created or any edge rewritten.
- If a target configuration declares `output_roles` but lacks a required role — for example alpha on `RedshiftColorCorrection` or `PxrColorCorrect` — conversion fails critically with `output_role_missing`. It never substitutes `outColor`, red or another component, creates no target CC and leaves the source network untouched so the material transaction can roll back. Configurations without `output_roles` keep legacy same-named output attributes and legacy suffix inference.

Current role boundaries: Maya `colorCorrect`, Arnold `aiColorCorrect` and V-Ray `VRayColorCorrection` expose RGB and alpha roles; Redshift `RedshiftColorCorrection` declares RGB roles only (no alpha); RenderMan `PxrColorCorrect` declares `resultR` / `resultG` / `resultB` only (no alpha). Converting an alpha-role chain to Redshift or RenderMan is therefore the same critical boundary.

**Input mask.** A configuration may declare an optional scalar `input_mask`; `PxrColorCorrect` uses `inputMask`. When such a CC is a source, the mask must exist, be undriven, readable and equal `1.0` within float32 tolerance. A connected (driven), missing, unreadable or non-1 mask reports critical `unsupported_mask` on the source CC before any target CC creation or edge rewrite; the mask is never approximated, discarded or copied. A constant `1.0` mask is an identity and needs no target counterpart (no shipped target declares `input_mask`).

**Serial and shared topology.** A source CC shared across channels produces one target CC. Serial source CCs are replaced link by link: each target input receives the original upstream plug or the preceding target CC output role, and each target output drives the next target input or the original downstream destination. No intermediate node or CC is cloned.

<a id="cc-replacement"></a>

## Upstream detection and in-place replacement

Detection starts from each connected material attribute and searches all upstream CC nodes using `listHistory()` (past only, `pdo=True`) plus recursive upstream input traversal, since Maya history can omit utility branches. It recognizes CCs at any depth, through intermediate nodes (`layeredTexture`, ramp, arithmetic, etc.), in serial chains and when shared. Generated target CCs and same-renderer source nodes are excluded from replacement.

Before any mutation the converter:

1. Reads and evaluates each source CC (mode, parameters, issues) and records its input and output edges. Edge snapshot includes every signal output pair except `message` plugs and destinations that are retired old CC input plugs. Snapshot query failures are critical `edge_snapshot_failed`.
2. Validates every required output role before creating or switching target nodes. Output-role or critical source issues abort with no target creation and no edge change.
3. Plans target mode and parameter operations for each source CC. Configuration/mode errors are critical; parameter issues are WARN.

Then it creates target CCs and stages mode, parameters and target inputs. Only after staging succeeds does it record the replacements, redirect every old source CC output edge to the new output role (`edge_redirect_failed` on failure), disconnect the old CC input (`input_disconnect_failed` on failure), resolve and connect the final material channel (`_connect_output`, critical on failure). The old CC node, its old input link state and all intermediate nodes stay in the scene; only this material's replaced links are changed, and created nodes are never deleted. An unused target node left by a failed attempt is not added to the batch reuse cache.

Same-renderer conversion (`source_renderer == target_renderer`) skips CC replacement entirely and reuses the existing CC chain unchanged. Source CCs shared by several channels, materials or batch items are converted once and reused through the source-to-target map; a target CC already generated in the batch is not rediscovered as a source. Nodes shared between the converted material and unselected materials follow the replacement because all signal outputs are redirected — this is why the scene must be saved first.

<a id="cc-transactions"></a>

## Shared replacement cache and transactions

- **Cache lifetime.** During `convert_all`, `begin_batch()` resets all state once. Each material calls `begin_material()`, which clears per-material issue deduplication, source entry cache and transaction tracking while retaining the batch `source CC -> target CC` reuse map and generated-target set. `reset()` / standalone conversion and `end_batch()` clear reuse and issue caches. Issues are deduplicated within a material by `(source CC node, target renderer, parameter or switch, reason code)`; messages carry source node, parameter, raw value, attempted value and reason. A failed target CC never enters the reuse cache; a successful shared source CC is reused by later materials.
- **Per-material transaction.** Each material opens a CC transaction before conversion. Rewrites tracked for rollback are downstream redirects (`redirect`), old input disconnects (`disconnect_input`) and new source-to-target mappings. If the material fails at any stage — critical attribute/bump/CC error, exception, or shading-engine commit failure — `rollback_transaction()` reconnects each rewritten destination to its original upstream plug in reverse order, reconnects each disconnected old CC input, removes that material's mapping entries and discards generated target entries. Earlier successful materials are unaffected. Rollback failures are logged ERROR, appended to `ConversionResult.rollback_failures` and `reason`, and set `restored = False`; confirmed rollback with no SG failure sets `restored = True` when changes existed.
- **Standalone transfer.** `CCConverter.transfer()` opens a local transaction when no material transaction is active. On exception it rolls back and re-raises; on a failed outcome it rolls back, appends rollback failures to `outcome.critical` and marks the outcome not OK. On success it commits (clears tracking).
- **Batch and Undo.** A batch wraps all materials in one Maya `undoInfo` chunk opened before the loop and closed in `finally`; if opening fails it logs WARN and continues without a chunk. One Ctrl+Z reverts the whole batch when the chunk exists. Per-material failures stay isolated; successful earlier materials remain converted. Progress callback exceptions are logged WARN and cannot abort the batch.

<a id="cc-failure"></a>

## Failure classification and degradation

| Outcome | Cases | Material / scene behavior |
|---|---|---|
| Success or neutral | Supported conversion; neutral parameters omitted | DEBUG only; no issue |
| WARN `issues`; material still `converted` with `with_issues` | Unknown/unreadable/driven/unmatched/ambiguous/unsupported source mode; source parameter missing/driven/read failure/malformed/non-finite/out-of-range/`writable: false`/non-writable algorithm; target parameter `not_mapped`, algorithm mismatch, range/`accepts` guard failure, ordinary write/readback/range failure; target renderer without CC config bypass `target_cc_missing`; confirmed derived-group recovery | Keep all other representable parameters and usable wiring. Unknown source mode writes no source parameters but still creates and wires the target CC using `target_modes`. Successful material counts `with_issues`; `convert_all` logs WARN |
| Critical; material fails and blocks new SG commit | `output_role_missing`; `unsupported_mask`; `mode_configuration_failed`; `mode_switch_failed` / `mode_verify_failed`; `node_create_failed`; source/target `input_*` query/read/write/verify/connect failure; `edge_snapshot_failed`; `edge_redirect_failed`; `input_disconnect_failed`; final output connect failure; `recovery_failed`; no-target-CC `bypass_connect_failed` or `bypass_input_missing` | ERROR; conversion stops before target wiring or SG commit; that material's rewritten CC edges roll back; rollback failures go to `rollback_failures` and `reason`; created nodes stay in the scene but are not cached |
| Unsupported topology with no target CC config | Indirect multi-hop or serial source chain when target renderer has no CC configuration | Non-critical `unsupported` reason (`multi-hop CC chain through <node>` / `serial CC chain through <node>`), source untouched, target material channel left unwired; material still counts `with_issues` |

<a id="cc-degradation"></a>

### Degradation when a CC configuration is missing

| Case | Behavior |
|---|---|
| The whole `config/colorCorrection/` directory is missing, has invalid files, or fails load validation | `ConfigLoader` logs ERROR and rejects the complete CC directory: no partial node index, target index or parameter contract is published. Source CCs are no longer recognized; generic attribute transfer connects the upstream plug (source CC output for a direct chain, intermediate node output for an indirect chain) to the target material attribute through `smart_connect`. The source network is untouched and no CC-specific issue is added because the config error was already logged at load time |
| An upstream CC node type is absent from the loaded configuration | It remains in the original chain and its connection passes through generic attribute transfer; no CC-specific conversion issue is added |
| Source CC recognized, target renderer has no CC configuration, direct CC with an upstream input connection | Connect that raw upstream input plug directly to the target material attribute, bypassing CC; source network untouched; non-critical WARN `target_cc_missing`. If that connection raises or fails: critical `bypass_connect_failed`, material fails |
| Same, direct CC with only a constant input (no upstream connection) | No raw input plug exists to bypass to; critical `bypass_input_missing`, material fails, target channel unwired; the constant is not copied to a nonexistent target CC |
| Same, indirect chain through intermediate node(s) or serial CC chain | Non-critical `unsupported` reason; source network untouched, target channel unwired; material still converted with issue |

<a id="cc-config"></a>

## Configuration contract and extension

- `config/colorCorrection/common.json` defines the common parameter names, `type`, `neutral` and `combine` (the seven parameters above; only `contrast_pivot` allows `neutral: null`). Common hue always measures degrees; per-node raw units use `period` / `center`.
- One file per Maya node type named `<node_type>.json`; top-level fields include `node_type` (must equal filename), `renderer` (registered in `config/renderers.json`, with material config for non-native renderers), `plugin`, `default_target` (exactly one true per renderer, required target modes), `input`, `output`, optional `output_roles`, optional `input_mask`, `target_modes` (ordered declared non-unsupported modes) and `modes`. Each mode has unique `id`, mutually exclusive `when` conditions on attribute values, optional `unsupported_reason` and `params`.
- Mapping fields: `parameter`, `attribute`, `encoding`; `algorithm` required for contrast/saturation/hue; optional `writable` (default true), `range` (raw attribute hard range), `accepts`, `derived`, `target_only`, and for linear contrast `fixed_pivot`; `period` and `center` only for `hue_degrees`. Native and common types are inferred from the central encoding table, never written as `type` on mappings; unknown encodings or fields are ERROR and reject the directory.
- Encodings: `identity_rgb`, `broadcast_float`, `pow2_stops`, `identity_float`, `plus_one_float`, `scale2_float`, `hue_degrees`, `uniform_rgb`, `uniform_rgb_float`, `power_contrast_rgb`, `power_contrast_float`, `hsv_hue_turns`, `hsv_saturation`. Derived encodings: `constant`, `power`, `shift_rgb`, `parameter_copy`. Fields and validation rules are documented in the [configuration reference](CONFIGURATION.md#cc-node-config); adding a codec or algorithm remains a code change.
- Matching and target selection use the JSON data; no renderer names, node types or attribute names are hard-coded in Python. Validating the CC directory checks structure, encodings/algorithms, ranges/guards/derived compatibility, unique `node_type`, one `default_target` per renderer and `target_modes`; full Config Validation additionally checks plugin load state and Maya attribute names/types/enums/hard bounds.

<a id="cc-related"></a>

## Related documents

- Home: [English](../../README.md) · [简体中文](../README_zh.md)
- Conversion reference: [English](CONVERSION.md) · [简体中文](CONVERSION_zh.md)
- Configuration reference (CC node configuration): [English](CONFIGURATION.md#cc-node-config) · [简体中文](CONFIGURATION_zh.md#cc-node-config)
- Compatibility guide: [English](../guide/COMPATIBILITY.md) · [简体中文](../guide/COMPATIBILITY_zh.md)
- Verification report: [English](../verification/COLOR_CORRECTION.md) · [简体中文](../verification/COLOR_CORRECTION_zh.md)
