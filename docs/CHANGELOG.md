# Changelog

[Home](../README.md) | [Chinese changelog](CHANGELOG_zh.md)

## v1.1.2 - 2026-12-29

### Added
- **Unified Markdown operation reports:** Every explicit Converter, Material Builder, Batch Builder (scan and build), Colorspace, Node Tools and configuration-validation operation now saves `logs/<scene>/YYYY-MM-DD_HH-MM-SS_<operation>[_<renderer>].md` with a structured body and a trailing `Detailed Log` raw log (including DEBUG). Logs are appended incrementally: non-DEBUG records flush immediately, DEBUG records flush when at least 0.25 seconds have elapsed since the previous flush, and completion flushes and finalizes, with no background timer; a same-directory temporary file then replaces the report atomically. Write failures warn once without redirecting to another directory, and the in-memory body remains copyable.
- **Converter Copy Report:** A split button and menu beside **Convert All Materials** copies the default body (matching the file body), copies the full text with complete DEBUG logs, opens the report and opens the report folder. Success briefly shows `Copied!` without a dialog; clipboard failure prompts and allows retry. When the file is deleted or writing failed, the body still copies from memory; full text is available only when record capture completed, and unavailable full content prompts instead of copying truncated logs. The body includes Overview, Summary, Issues & Failures, Material Results, Network Changes and Diagnostics with success-rate denominators, separate clean/with-issue success counts, failure/rollback evidence, suggestions for known reason codes, per-material status, deduplicated network-operation statistics and aggregated diagnostics.
- **History log management:** The Log tab adds **Open Log Folder**, while **Clear Log** clears only the live log. Root `logs/` is in `.gitignore`, the release package excludes logs, and copy-install upgrades preserve and merge the previous installation's `logs/` history.
- **Logger structured events:** `LogRecord` adds optional `event`/`details` plus synchronous sinks independent of `drain()`; conversion, builder, colorspace and validator records carry structured material, channel, reason code, parameter values, slots and node snapshots. Exported report body, full text and Log-copy text receive best-effort redaction of paths, current usernames and machine names without rewriting live log records, with unified Markdown handling for tables, node names, multiline errors and code fences.

## v1.1.1 - 2026-12-29

### Emission conversion

- Corrected emission intensity across materials. The converter scales constants using the scene's Arnold OpenPBR `nitsPerUnit` and Redshift OpenPBR unit setting.
- Conversion to `VRayMtl` now combines constant colors and weights directly without adding multiplication nodes. When textures or animation from `PxrSurface` or other sources prevent exact scaling, the converter retains usable inputs and warns about lost adjustments. Check brightness in a test render.
- When a driver connects to `RedshiftMaterial.emission_weight`, the converter warns that Redshift may ignore shader connections.

### Known limitations

- The new [guide by conversion direction](https://github.com/GamingNowEdward/materialConvert/blob/v1.1.1/docs/KNOWN_LIMITATIONS.md) lists losses, warnings and manual checks for subsurface scattering, color correction, metalness and other settings.
- Of 25 emission render comparisons in Maya 2027, 17 met the accuracy thresholds, 5 showed expected differences with warnings, and 3 fell short. Review Redshift highlights, reflections and driven weights.

## v1.1.0 - 2026-12-27

### Added
- **RenderMan 28 / Maya 2027 `PxrSurface` support**: `config/material/PxrSurface.json` registers `PxrSurface` (`RenderMan_for_Maya`, renderer `renderman`, display name `RenderMan PxrSurface`, suffix `_pxrSurf`) for bidirectional Material Converter conversion and Material Builder / Batch Builder. It adds shared mappings where supported, explicit warnings for unmapped source values, `PxrBump` / `PxrNormalMap` standalone bump/normal nodes in `config/bumpNormal.json`, real-node scalar `PxrDisplace` (`dispScalar` input, `dispAmount` scale, `outColor` output) displacement, and skips the Alpha Is Luminance fix for RenderMan (`alpha_is_luminance: false`).
- **Dedicated shading-engine slots and foreign-pattern warnings**: `config/renderers.json` accepts `surface_slot`, `displacement_slot` and `native_patterns`; RenderMan declares `rman__surface` / `rman__displacement` and its native node patterns (`PxrTexture`, `PxrRemap`, `PxrDispTransform`, `PxrMetallicWorkflow`, `PxrMix`, `PxrArithmetic`, `PxrLayer`, `PxrLayerMixer`). Conversion and Builder use dedicated slots when present and fall back to standard slots (Builder logs WARN). Conversion refuses to overwrite an unrelated connection in a target slot before rewiring, snapshots source/target/standard slots, disconnects only the converted source material or displacement on old slots, and rolls back only touched `(sg, slot)` pairs. Foreign native patterns upstream report WARN issues; non-neutral unmapped source values report `no target mapping; source value omitted`.
- **Joint metalness model for `PxrSurface`**: new `material.metallic_model` schema and config plus `core/scene/metallic.py` and read-only `core/scene/texture_stats.py` implement forward approximation and reverse inference from constants or verified single-channel grayscale PNG statistics. Only target material attributes are written and existing scene plugs connected: no helper, arithmetic, pre-conversion, `PxrMetallicWorkflow` or metalness compensation nodes are created, and source `file` nodes / shared upstream attributes are never edited. Every approximation, adopted input, loss and ambiguous/rejected inference is a WARN `issue`; the Alpha Is Luminance fix is skipped for cross-renderer export of a metallic-model source. Reverse inference validates the template, exponent family and verified inverse-transparency plug, warns that the original channel is not uniquely recoverable, assumes B=1 at m=1 where it is unobservable, warns when `C≈f0` removes face discrimination, and rejects mismatches without guessing. RenderMan Builder uses the same model (metallic texture through `outColorR`, missing metallic defaults to m=0).
- **RenderMan `PxrColorCorrect` and CC output roles**: new `config/colorCorrection/PxrColorCorrect.json` (renderer `renderman`, `inputRGB` / `resultRGB`, RGB output roles `resultR` / `resultG` / `resultB`, no alpha output) maps gain (`rgbGain` / `exposure`), offset via linked `outputMin` / `outputMax`, gamma, normalized power-curve contrast with `contrastPivot`, and HSV saturation/hue components. CC configurations can declare `output_roles`; every required source output role is resolved and redirected to the matching target role, and a target missing that role (for example alpha on `RedshiftColorCorrection` or `PxrColorCorrect`) fails critically with `output_role_missing` before target CC creation/rewiring, rolls back CC edges and does not commit SG wiring. New encodings/derived outputs (`uniform_rgb`, `uniform_rgb_float`, `power_contrast_rgb`, `power_contrast_float`, `hsv_hue_turns`, `hsv_saturation`; `shift_rgb`, `parameter_copy`) and the shared pure module `cc_algorithms.py` make V-Ray `advanced_gain` contrast writable as a normalized power curve with linked pivot when `gamma=1.0` is neutral and contrast/pivot are positive; legacy generic `power` mappings remain approximate/detection-only. `PxrColorCorrect` declares `input_mask: inputMask`; a source mask that is connected, missing, unreadable or not 1 fails critically with `unsupported_mask` before target creation/rewiring to protect the original network.

### Changed
- Renderer registry schema/validation now covers dedicated slots, native patterns, `material.metallic_model` fields and CC `output_roles` / `input_mask`; `ConfigValidator` verifies metallic-model attributes, input-mask attributes and output-role attributes against temporary Maya nodes.
- CC conversion now reads derived mappings on the source side and validates linked derived attributes (such as PxrColorCorrect `outputMin`/`outputMax` and V-Ray `adv_base` pivot); missing or inconsistent linked attributes report WARN issues and fail that parameter. Target writing resets other exact writable paths to raw neutral before writing the selected path and merges HSV hue/saturation component writes into one vector operation. A target renderer without a CC configuration bypasses a direct connected CC with WARN `target_cc_missing` instead of a silent bypass (`bypass_connect_failed` remains critical on connection failure), serial and multi-hop CC chains report unsupported issues, and constant CC input remains critical (`bypass_input_missing`).
- Builder records unsupported input channels, missing target mappings and missing bump/normal/displacement configurations as build issues rather than silently skipping; scalar channels apply `builder_prerequisites`; material output attributes and dedicated SG slots are config-driven; Batch Builder scopes texture statistics to one batch. Bump/normal conversion with no usable input connection reports a WARN issue, and attribute/displacement connection queries restrict to incoming connections to avoid downstream miscounts.
- PxrSurface metalness is an approximation, not exact metalness: the 0.8 split and exponents were fitted in-sample to limited sets (means about 0.50–0.61 and 0.94–1), require static linearized PNG statistics (non-interlaced 1/8-bit grayscale or 8-bit RGB up to 4096² pixels and 64 MiB), and are not extrapolated to low metalness, UDIM, animated maps, arbitrary channels or other lighting. Packed RGBA is not assumed to be inverse metalness; unsupported/unreadable inputs use the documented WARN fallback (unreadable metallic uses conservative m=0). Constants and statistics are static and require reconversion after texture edits.
- PxrColorCorrect cross-render reference evidence (24 synthetic ACEScg patches, 42 links, 34 passing at the inclusive 0.05 max-AE threshold, worst passing 0.000737; scalar conversions used uniform RGB controls) rejects RenderMan ↔ Arnold contrast/pivot (0.500000 each), RenderMan ↔ Redshift updated contrast (0.684328) and RenderMan ↔ V-Ray saturation (0.098738). V-Ray contrast conversion requires positive inputs and positive pivot. The evidence does not establish arbitrary combinations, signed inputs, masks or independent alpha, and converter guards can be narrower.

### Tests
- New pure tests: `tests/test_builder_integration.py`, `tests/test_cc_output_roles.py`, `tests/test_cc_renderman.py`, `tests/test_metallic.py`, `tests/test_sg_slot_transactions.py`, `tests/test_texture_stats.py`; extended `tests/test_config_loader.py`, `tests/test_config_validator.py` and `tests/test_attribute_converter.py`. New live coverage in `tests/mayapy/test_pxrsurface_renderman_live.py` with `RenderMan_for_Maya` added to the shared plugin support list. Added `scripts/isolated_render_threads.py` and `tests/mayapy/test_isolated_render_threads_live.py` for isolated renderer CPU-thread-limit preparation, launch and log/EXR evidence checks.

### Documentation
- `README.md` / `docs/README_zh.md`: RenderMan `PxrSurface` conversion and Builder, metalness approximation warnings and boundaries, dedicated SG slots, CC output-role boundary and `PxrColorCorrect`, configuration-driven registry/CC extensions, updated project tree.
- `docs/INSTALL.md` / `docs/INSTALL_zh.md`: RenderMan for Maya 28.0 on Maya 2027 requirements and troubleshooting.
- The [material conversion](reference/CONVERSION.md) and [color correction](reference/COLOR_CORRECTION.md) references describe mappings, approximations and failure handling by channel and mechanism. See the [material](verification/MATERIALS.md) and [color correction](verification/COLOR_CORRECTION.md) reports for measurements.
- **Documentation layout reorganization**: restructured the bilingual documentation into 12 English/Chinese pairs under `README.md` / `docs/README_zh.md`, `docs/INSTALL.md` / `docs/INSTALL_zh.md`, `docs/CHANGELOG.md` / `docs/CHANGELOG_zh.md`, `docs/guide/{USER_GUIDE,COMPATIBILITY}`, `docs/reference/{CONFIGURATION,CONVERSION,COLOR_CORRECTION}`, `docs/development/{ARCHITECTURE,TESTING}` and `docs/verification/{MATERIALS,COLOR_CORRECTION}`. Updated the `AGENTS.md` reference index, relative links across the documents and the release tests for the new 12-pair layout; preserved the compatibility anchors `reference/CONFIGURATION#cc-node-config`, `verification/COLOR_CORRECTION#cc-results`, `verification/COLOR_CORRECTION#cc-live-verification` and `#cc-live-verification-current`, and old `CONVERSION_SPEC#cc` links now point directly to `reference/COLOR_CORRECTION`.
- **Homepage navigation**: the `README.md` / `docs/README_zh.md` top navigation and documentation index now link to the new guide, reference, development and verification documents.

## v1.0.0 - 2026-12-24

### Added
- Standalone drag-and-drop `install.py` for Maya with a dark, English confirmation window styled by `material_convert/ui/styles.py`: it shows the package version and both actual installation paths, preselects neither mode, keeps Install disabled until a mode is chosen, and writes nothing before confirmation.
- In-place reference and copy installation modes. The in-place Shelf button launches `main.py` from the extracted package folder; copy mode copies the release files to `materialConvert/` inside Maya's user scripts folder so the extracted source can be deleted afterwards. Switching modes preserves the other folder.
- Managed Shelf button creation on the current Shelf and in-place updates identified by a stable command marker across all shelves, using the new standalone material-sphere icon (`icons/materialConvert.svg`, `materialConvert-32.png`, `materialConvert-48.png`), with the Shelf layout saved for Maya restarts.
- Existing copy-installation detection (version and location), overwrite confirmation, complete old-folder backups including custom JSON configuration under the sibling `materialConvert_backups/` directory with the backup path reported, new-configuration activation, refusal of unknown, linked, same or nested destinations, and file/Shelf rollback with rollback-failure reporting when an install fails.
- `VERSION` (`v1.0.0`), `material_convert.__version__` and the versioned main-window title (`Material Builder & Converter v1.0.0`), plus automatic main-window launch after a successful installation.
- Strict-whitelist release builder `scripts/build_release.py` for `materialConvert_v1.0.0.zip` (single top-level `materialConvert/` folder, required `LICENSE`, bilingual document/link/anchor and sensitive-content checks, deterministic ZIP plus `.sha256` sidecar) and `scripts/verify_release_package.py` for isolated temporary-profile `mayapy` package verification.
- Bilingual [installation, upgrade and manual uninstall guide](INSTALL.md) / [安装、升级与手动卸载](INSTALL_zh.md), updated English and Chinese READMEs, and offline installer/release tests (`tests/test_installer.py`, `tests/test_release_build.py`).
- GitHub Actions test workflow now only runs for `main` pushes and pull requests, validates the release source and no longer builds or uploads trial packages; the release workflow builds the package once for manual runs and `v*` tags with read-only default permissions, and a separate tag-only draft release job with `contents: write` reuses the uploaded archive, checksum sidecar and extracted release notes.
- Failed updates of an existing managed Shelf button now restore the previous command, icon and command type even when Maya applies only part of the update before raising, in both in-place and copy installations, and report rollback failures without hiding them.
- Automatic main-window launch and manual `runpy` launch remain available; legacy Shelf buttons that modify `sys.path` and execute `main.py` still work, and loading a different package copy now replaces only this project's previously loaded modules.

### Changed
- Removed `copy_launch.bat` and its README/setup instructions; use the installer, the manual `runpy` command or an existing Shelf button instead.
- `main.py` resolves the project root through the complete project marker set and tolerates reloading from another extracted/installed copy while protecting unrelated modules.
- The UI stylesheet also styles radio buttons and disabled buttons for the installer dialog and main window.

### Tests
- Final offline verification: `python -m pytest tests/ -q` passed **778 tests**; `python scripts/check_no_silent_pass.py` passed; the Chinese-character check on `.py` files produced no output; `git diff --check` passed.
- Release validation (`python scripts/build_release.py --validate-only --tag v1.0.0`) passed with **97 members**, **162 local links** and **7 bilingual pairs**. Local build produced `materialConvert_v1.0.0.zip` with a matching `.sha256` sidecar; ZIP inspection confirmed a single `materialConvert/` root, fixed timestamps, required `LICENSE`, new icons and screenshots, and no tests, scripts, workflows, caches or `copy_launch.bat`.
- `scripts/verify_release_package.py` passed in throwaway `MAYA_APP_DIR` profiles on **Maya 2024 and Maya 2027**: extracted the archive into temp paths with spaces/non-ASCII characters, loaded the package and configuration from the source release, completed the copy-install transaction with an in-memory Shelf adapter, deleted the extracted source, and loaded the installed copy from the new profile.
- `mayapy tests/launcher_smoke.py` passed on **Maya 2024 and Maya 2027** in throwaway profiles, covering six launch orders, the versioned window title, busy-window protection and main-window reload without touching user Maya settings. Manual extraction confirmed the archive is complete for the installer (`is_installer_root`, `VERSION`, stylesheet loading, `LICENSE`, no `copy_launch.bat`).
- Not executed: a live Maya GUI drag-and-drop/Shelf-save session (only the in-memory Shelf adapter and automated dialog tests were used, so user settings were not modified) and the full mayapy conversion integration suite; conversion logic is unchanged in this release alignment.

## 2026-12-23

### Documentation
- **Standalone bilingual color correction verification report**: moved the long-lived experiment conclusions out of Chapter 7 of the conversion specification into a standalone bilingual report (originally `CC_VERIFICATION.md` / `CC_VERIFICATION_zh.md`, now [COLOR_CORRECTION.md](verification/COLOR_CORRECTION.md) and [COLOR_CORRECTION_zh.md](verification/COLOR_CORRECTION_zh.md)), covering conditions, methods, historical and latest live-scene results, complete color-chart and synthetic-board tables, and applicability limits in both languages. Chapter 7 of the conversion specification now keeps a short overview and compatibility anchors pointing to the new document; relative links in the conversion specification, config guide, tests README, README, AGENTS.md and changelog were updated accordingly.
- **Temporary work identifiers removed from deliverables**: replaced internal work-stage labels in test docstrings and comments with module-responsibility descriptions, removed temporary tool and local-archive path references and call examples from the verification documentation, and replaced temporary path references in changelog entries with descriptive wording.

### Tests
- Verification for the documentation cleanup: all relative Markdown links and anchors checked with **0 broken links**; the Chinese-character check on `.py` files produced no output; `scripts/check_no_silent_pass.py` passed; `python -m pytest tests/ -q` passed with **735 tests**. No Maya integration tests were rerun for this documentation-only change.

## 2026-12-19

### Tests
- **Latest live-scene retest after the renderer-registry and CC mapping fixes**: Arnold and V-Ray each converted 203/203 `RedshiftMaterial` nodes with 0 failures, and 49/49 participating CC effective-multiplier checks passed; 4 source CCs serving only excluded `RedshiftStandardMaterial` nodes remained unchanged. Materials with issues dropped from 46 to 1 for Arnold and from 41 to 37 for V-Ray. The remaining 36 V-Ray Saturation hints and one Contrast `not_writable` hint per target are expected degradation. CC in-place replacement, shared reuse, serial chains and constant inputs were verified, as was cross-stage failure propagation from failed source parameters to dependent target Gamma writes. No rendering was performed. See [latest live-scene verification](verification/COLOR_CORRECTION.md#cc-live-verification-current) for environment, scope, boundaries and results. The 2026-12-18 registry and CC changes remain listed below.

## 2026-12-18

### Added
- **Centralized renderer registry**: `config/renderers.json` declares valid renderer IDs, node naming abbreviations (`short_name`), the Alpha Is Luminance policy (`alpha_is_luminance`) and native Maya groups (`native`). A new pure-Python `core/config/renderer_registry.py` shares parsing, defaults (renderer ID fallback for abbreviations, `true` for the policy, `false` for `native`) and structural validation between `schema.py` and `ConfigLoader`. Registered but unused entries are allowed; `native` groups may omit material configs but cannot be used as `material.renderer`; non-native CC/bumpNormal sections require a material config. Missing, malformed or structurally invalid registries log ERROR, never fall back to a built-in renderer list, publish no dependent configs and avoid cascading unknown-renderer errors; standalone CC directory validation remains independent of the registry, materials and bumpNormal.
- **Virtual renderer extension verification**: a temporary test directory registers `nova` (`short_name: "nv"`, `alpha_is_luminance: false`) with a `NovaMaterial` material plus optional CC and bumpNormal configs, verifying full offline validation, `ConfigLoader` discovery, the material data used by the UI, the custom abbreviation and policy, and whole-group SKIP for a missing plugin. Changing the material renderer to `novaa` reports unknown renderer, removing `short_name` falls back to `nova`, and registering an unused entry alone passes. The virtual renderer is not added to shipped configs.

### Fixed
- **Duplicate JSON keys in `renderers.json` were silently overwritten**: duplicate keys are now errors across top-level fields, renderer IDs and renderer-entry fields, even when the repeated values are identical; messages include the duplicate key and field path. Any duplicate rejects the entire registry and withholds material, CC and bumpNormal configs that depend on it, while independent non-renderer configs still load. The duplicate-key check applies only to `renderers.json`.
- **`ConfigValidator` mixed configuration directories**: offline structure checks, raw configuration reads and Maya entity checks now use the configuration directory of the injected `ConfigLoader`, preventing a custom configuration directory from being mixed with the shipped one.
- **Missed `accepts` guards for `contrast` / `contrast_pivot`**: source evaluation applies `accepts.range` / `values` / `requires` after decoding to common values, and target mode evaluation and encoding apply the same guards. Neutral contrast keeps neutral handling without validating or writing its pivot; for non-neutral contrast a dynamic pivot guard failure reports `contrast_pivot` and blocks the contrast write, while a contrast guard failure also removes the associated pivot; a `fixed_pivot` uses a declared constant pivot and does not require or validate a dynamic pivot mapping. Guard-failed parameters are removed from common parameters on the source side and excluded from the target mode's representable set on the target side, affecting target mode selection. Findings use structured non-critical WARN `CCIssue` records with existing deduplication and keep target CC creation and usable wiring intact.
- **`accepts.requires` depended on mapping declaration order**: dependency checks now use a stable unavailable set, so failure evaluation does not depend on parameter mapping order.
- **Failed source parameters were treated as neutral during target planning**: source decoding now exposes usable common parameters together with an unavailable-parameter set, and target planning evaluates every candidate mode independently from that source state. An `accepts.requires` reference to an explicitly failed parameter reports `unsupported_combination` instead of falling back to neutral; explicitly neutral values and source-undeclared parameters with a contract neutral value still use that neutral value, while missing parameters without a neutral value do not satisfy the dependency. Target parameters excluded because a required source parameter is unavailable reduce the actual representable count used for mode selection, while other representable parameters, target CC creation and valid wiring remain. Source-parameter issues and dependent-target issues can be reported separately. Source-parameter issues and dependent-target issues can be reported separately.
- **Partial failures in repeated `gain` / `offset` mappings lost the distinction between usable values and trustworthy dependencies**: when several native source attributes contribute to one common `gain` or `offset` and only some contributions fail, valid contributions are still combined and remain writable; the parameter is nevertheless unavailable as a target `accepts.requires` dependency.
- **Target mode capability was overestimated after dependency failures**: parameters removed by source failures or failed `requires` checks are no longer counted as representable, so target mode selection uses the actual supported set.

### Changed
- **Config-driven Alpha Is Luminance and node naming**: replaced the Redshift string branch in `attribute.py` with the injected `ConfigLoader.alpha_luminance_enabled()` policy lookup; removed `node_utils.RENDERER_SHORT` and its three consumers (bump/CC/displacement), now using `ConfigLoader.get_renderer_short_name()`. For existing valid configs, the renderer registry refactor itself preserves renderer IDs, node naming, Alpha Is Luminance behavior and conversion results; `material.short_name` remains only the converted-material naming suffix and is distinct from the renderer abbreviation.
- **Unified renderer validation**: removed `VALID_RENDERERS`, `VALID_CONFIG_RENDERERS` and the `maya` string exception from `schema.py`; material/CC/bumpNormal membership and cross-references now come from the registry, and using a `native` group as `material.renderer` is ERROR. The loader withholds unregistered/native materials, unregistered or unbacked bumpNormal sections, and unregistered or unbacked CC configs; CC still rejects the whole directory atomically. Plugin ownership stays at material/CC-node level with no renderer-level plugin field.
- **CC guard and dependency behavior change**: the renderer registry refactor itself preserves conversion behavior for valid existing configurations, whereas the completed CC `accepts` guards and failed-state propagation intentionally reject combinations that were previously allowed incorrectly. A target parameter whose `accepts.requires` references an explicitly failed source parameter is no longer written, and guard-rejected parameters are no longer treated as neutral; other representable parameters and valid wiring remain. Shipped JSON configurations are not changed to hide this difference.

### Tests
- Final pure-Python verification: **735 tests passed**; CC mapping and conversion targeted suite: **186 passed**; formal configuration `schema.run_all()` reported no ERROR/WARN; `scripts/check_no_silent_pass.py`, `git diff --check` and the Chinese-character check on `.py` files passed. Runtime business code no longer contains renderer whitelists, `RENDERER_SHORT`, or renderer-specific branches such as `target_renderer == "redshift"`.
- Final Maya 2024 full regression after the cross-stage failure propagation fix: **119 total, 116 passed, 0 failed, 3 skipped**. The three skipped displacement tests require a cross-renderer pair with the required real displacement nodes and match the previous historical baseline. Environment: Maya 2024, Python 3.10.8, ACES OCIO configuration loaded, `mtoa`, `redshift4maya`, `vrayformaya` and `lookdevKit` loaded.
- This closeout ran the full offline suite and Maya integration suite. It did not rerun customer live-scene conversions, rendering or color-chart validation; historical live-scene, rendering and color-correction results remain historical and are not new validation.

## 2026-12-17

### Added
- **Final color-correction (CC) behavior**: source mode is selected once per collection and cached as one analysis; missing/ambiguous switches, read failures, driven switches and unsupported source modes report an unknown/unsupported mode; source parameters missing/driven/read-failed/unrepresentable/`writable: false`, out-of-scope or unverified or ordinary target parameter write/readback failures become deduplicated WARN `issues` and keep usable wiring, while an unknown source mode still creates and wires the target CC using `target_modes`. Pure-Python `cc_parameters.py` and `cc_mapping.py` implement the common parameters (`gain`, `offset`, `gamma`, `contrast`/`contrast_pivot`, `saturation`, `hue`), exact source-mode matching, target selection (full coverage → most represented parameters → `target_modes` order), algorithm-family/pivot checks and ordered encoding/readback with float32 tolerance. Mode switches and `derived` outputs are written in order; target mode configuration/selection, target mode switch set/readback/verify, node creation, CC input handling or critical wiring failures block the SG commit as critical; when derived-parameter group recovery on the same native CC cannot be confirmed, critical `recovery_failed` blocks the SG commit as well.
- **Single-source color-correction configuration**: `config/colorCorrection/` is the single source (`common.json` plus one `<node_type>.json` per node, unique `default_target` per renderer); mappings declare `writable`, `accepts` and `derived` capabilities with no renderer hardcodes or helper nodes. Source-read merging removes duplicate cache fields; mapping cleanup removes mapping `type` and the `common.json` hue period, derives native/common types through `cc_encoding.py`, and migrates all built-in configs, tests and guides with no old-format dual read.
- **Measured mappings and 0.05 limit**: Redshift `updated` supports Saturation S in [0,1] to Arnold `saturation`; Gamma g in {1.5,2} with Level L in {1,1.25,2} goes to Arnold (`gamma=g`, `multiply=L`, `exposure=0`) or V-Ray `advanced_gain` (`adv_contrast=g`, `adv_base=1`, `adv_brightness=L**g`, one gain path). V-Ray Advanced saturation uses native 0 as neutral; nonzero values including +1 remain report-only. In Redshift `updated` inputs, S>1, S<0, Level<0, unmeasured Gamma/Level, Gamma+Saturation (Arnold), saturation to V-Ray and non-neutral contrast report WARN while keeping representable parameters; images are not scanned and unknown texture pixels are assumed nonnegative. The **0.05** linear RGB absolute channel limit applies only to 24 ACEScg ColorChecker patches against Redshift 2027.1.0 updated mode: Saturation 0.7/Level 2 → Arnold 0.00580 pass (V-Ray 0.18616 report-only), Gamma 1.5/Level 1.25 → 0.00316 pass both, Contrast 0.1 → 0.21662 report-only. No new render results were produced in this closeout.
- **In-place CC replacement and shared networks**: cross-renderer conversion replaces upstream CC nodes in place, including intermediate chains at any depth and serial CC chains. It transfers the connected input or constant RGB (verified by readback), redirects all downstream signal plugs—including source material and unselected materials sharing the CC—to the replacement, disconnects the replaced old links and keeps the old node. Intermediate nodes stay in place; no clones or CC compensation nodes are created. Same-renderer conversion reuses the existing CC chain, and a shared source CC is converted once per batch and reused. **Save the scene first:** in-place replacement changes the original network and can affect unselected shared consumers. Batch conversion is one Undo chunk; a failed material rolls back its CC rewiring and reports rollback failures while earlier successful materials stay.

### Changed
- **Alpha Is Luminance logging** now uses `INFO` for newly enabled nodes and `DEBUG` for nodes already enabled. Neither adds an issue. Failures still log `WARN` and add a non-critical issue. The enabling rules are unchanged.

### Tests
- In-memory scene checks for Arnold and V-Ray each confirmed 203/203 shading group assignments and 49/49 CC replacements (48 color outputs and one red component). Issues affected 9 and 40 materials respectively, including Alpha Is Luminance changes, one unwritten contrast per target and 36 unwritten saturation values for V-Ray. These 9/40 counts predate the Alpha Is Luminance logging change; no new totals are inferred. No rendering or scene saves.
- Latest verification: **606 offline tests passed** and **5 targeted Maya 2024 Alpha Is Luminance tests passed**. The earlier full-suite results above (605 offline; 116/119 Maya 2024) remain historical.
- Merged duplicate downstream wiring tests and moved CC experiments out of the repository (not part of the shipped deliverables). The default suite passed 605 tests. The experiment tools passed 54 tests and 54 subtests separately.
- Guard: `python -B scripts/check_no_silent_pass.py` passes.
- Maya 2024 integration suite passed 116 of 119 tests. Three displacement failure tests were skipped because no cross-renderer pair met their node requirements.

## 2026-12-16

### Fixed
- Color correction parameter read and write failures now appear in `ConversionResult.issues` and count toward `with_issues` in the batch summary. Each affected material reports the same failure only once, even when multiple channels share a node. These warnings do not interrupt valid connections or change parameter mappings.

### Changed
- Reorganized `material_convert.core` into `config`, `scene`, `texture`, `conversion`, `builder`, and `colorspace`. The five public core exports and root JSON directory are unchanged. Scripts importing moved modules must update their paths. For example, replace `from material_convert.core.config_loader import ConfigLoader` with `from material_convert.core import ConfigLoader`. Import build and conversion results from `material_convert.core.builder.results` and `material_convert.core.conversion.results` respectively. `tests/test_core_architecture.py` guards the domain dependency direction, relative internal imports, removal of legacy flat modules, and offline imports.
- The Maya launcher now loads the private `material_convert` package by path. Reopening the tool preserves other tools’ modules and import order. For custom scripts, change `from core...` and `from ui...` to `from material_convert.core...` and `from material_convert.ui...`.
- Material JSON now declares which colors include their weights and which channel controls are unsupported. Conversion and configuration validation share the rules. The first declarations cover V-Ray emission and SSS.

### Removed
- Removed the Conversion Preview (Dry Run) workflow: the **Preview Conversion** button, inline preview panel, **Convert Selected**, per-material revalidation, and the `DryRun` log source. The Log tab no longer offers the **Dry Run** preset or **View in Log** navigation. The Converter tab keeps **Convert All Materials** and its progress and result reporting.

### Documentation
- **Added the KitBash3D Storefronts material conversion test report** (English and Chinese): 1,320 conversions across 30 directions, all passing. Round-trip checks matched all reference values in 1,109 cases; the remaining 211 differ only in parameters of disabled channels (V-Ray merges emission color and weight, missing `subsurfaceRadius`/`subsurfaceScale` in the SSS mapping, etc.).
- **Moved both changelogs into `docs/`**, refreshed the `README.md` / `docs/README_zh.md` directory trees with alphabetical ordering and the complete `docs/` file list, and linked the report from the test guide `tests/README.md`.

## 2026-12-15

### Added
- **Batch Builder keeps each texture candidate's channel settings.** Choosing Glossiness enables inversion and switching back to Roughness clears it. Normal and Bump candidates also retain their own connection modes.
- **Review and resolve texture conflicts before building.** Search or filter unresolved, unparsed and edited files. Confirm a recommendation, choose another texture, reassign a channel, ignore or restore a file, rename a material or undo an edit. **Skip Materials With Conflicts** now skips only groups with unresolved choices. A missing chosen file skips the affected group without substituting another texture.
- **Separate by Directory** keeps same-named materials in different folders distinct. **Group Resolution Variants** brings files such as `rock_BaseColor_2K` and `rock_BaseColor_4K` into one channel. Both options default to off. Recommendations use filename markers for bit depth and resolution, then channel priority and stable file order.
- **Preview Conversion** displays a read-only preflight below **Conversion Settings**, with a material checklist on the left and details on the right. Results are grouped by `Ready`, `Warning`, `Blocked` and `Skipped` status. Only `Ready` items are checked by default. Review warnings and opt in individually. **Convert Selected** rechecks each material and logs why any stale items were skipped. **Convert All Materials** remains available without a preview.
- **View in Log** opens the selected material’s entries for the current preview. The `DryRun` source records material statuses, individual findings and linked nodes, with one summary per run.

### Fixed
- **Converting to V-Ray respects emission weight.** A white emission color with zero weight now stays dark. Textures with unit weight keep their connections. Preview and conversion logs also identify the SSS controls that `VRayMtl` cannot transfer.
- **Conversion Preview reads the correct bump or normal strength.** Arnold normal maps use `strength` and bump nodes use `bumpHeight`. Unreadable strength values now produce a linked warning. If the value changes after preview, **Convert Selected** skips that material and continues with the others.
- **Conversion Preview and conversion no longer trigger unknown node type warnings for unloaded renderers.** Bump and normal detection now follows the material's incoming connections, so Arnold conversions work without querying unavailable Redshift node types.
- **Failed conversions preserve shared texture settings.** The converter now enables `alphaIsLuminance` only after conversion succeeds and all required shading engine (SG) connections are in place. A failed SG snapshot, displacement setup or connection leaves the original setting intact. Successful conversions without an SG still get the fix.
- **Batch Builder keeps all texture conflicts when Include Subfolders is on.** Each material and channel has one conflict record covering candidates both within and across directories. The preview shows the selected file and all rejected files, and **Skip Materials With Conflicts** also catches conflicts confined to one subfolder.
- **Colorspace uses the same filename rules for Refresh and Apply.** Revalidation checks current channel aliases, manual `Ignore` entries and available OCIO spaces. **Apply Selected** considers sibling filenames when identifying shared keywords and only traces the selected shader networks. Changes that invalidate a recommendation still prevent the write.
- **Batch Builder and Colorspace now keep manual `Ignore` entries during fallback.** Each directory falls back independently when ignoring shared keywords leaves no matches. A filename containing both `nrm` and `nrm16` counts only once toward the threshold for `nrm`.

## 2026-10-26

### Changed
- **Single-letter channel markers are no longer built in**: the global `short_suffixes` table (`d`/`b`/`n`/`p`/`s`/`g`/`r`; last token only, with a per-directory co-occurrence gate) was removed. It could not see `_top` / `_front` / `(g000)` variants, and its per-library semantics (`_r` = reflection in one library, roughness in another) could not be reconciled without hard-coding libraries. Write the letters you need in the **Custom Channel Names** panel instead — there they are ordinary aliases (any position, with `letter + number` glued matching). Authoring guide: `README.md` → *Custom Channel Names*

### Added
- **Ignore keywords** (`texture_channels.json: ignore_keywords`): file names carrying one of these tokens (`preview`, `thumb`, `demo`, `render`, `swatch`, `gross`, `hires`, `clay`, …) are skipped entirely instead of being reported as unparsed. `page` is deliberately **not** in the list: it is a material name in some libraries (`xxx_page_b.jpg`)
- **Recursive Batch Builder scan**: `TextureScanner.scan(directory, recursive=True)` walks every subdirectory, scanning each one independently (the common-token decision is per set) and merging the results; the Batch Builder tab gained an "Include Subfolders" checkbox
- **Session-only channel-name overrides in the Batch Builder**: a collapsed-by-default "Custom Channel Names" panel pre-fills every channel with an empty value, grouped into **three side-by-side editors** (Color / Scalar / Geometry, by the channel `type`). Channel names are matched case-insensitively; a filled row **replaces** that channel's aliases; an empty row keeps `texture_channels.json`; an `Ignore = tok1, tok2` row marks tokens that must never be read as a channel marker (the manual counterpart of the set-wide common-token detection — useful when a suffix appears in too few files to be auto-detected). Nothing is written to disk: the editor is applied and the scanner rebuilt on Scan. The same overrides reach the Colorspace tab through the shared `ConfigLoader` (`ColorSpaceMatcher.reload_name_driver()`), so both tabs always match names identically

### Fixed
- **`NameDriver` matched the file name together with its extension**: the colorspace name driver normalised `rock_col.jpg` as one string, so a ≤3-letter alias right before the extension (`_col`, `_dif`, `_nrm`, `_sss`, `_bmp`, `_rgh`) never matched (the substring fallback requires ≥4 characters). It now matches the stem, so the Batch Builder scanner and the Colorspace name driver agree again (measured on a 37k-file library: `_dif` alone accounted for 205 misses)
- **Channel conflicts were resolved by name order only**: when two files mapped to the same common attribute, the first name won — which kept `Gloss` over `Roughness` and `bump` over `normal`. Channels now carry a `priority` (`texture_channels.json`), and the comparison key is `(bit depth/resolution, priority)`, so **Roughness beats Glossiness** and **Normal beats Bump** regardless of name order; a tie still keeps the first file in name order. `_record_conflict()` also adds a replacing candidate to `candidates`, so `kept` is always part of it
- **A file carrying two channel markers was split into its own material**: `_parse()` stripped only the **first** matched marker, so a file like `concrete-53_s050-g025.jpg` (specular + gloss) became `concrete_53_g025` while `concrete-53_d100.jpg` became `concrete_53` — one texture set turned into two materials. Every matched marker is stripped now, so both collapse to `concrete_53`. Parentheses are treated as separators too (`concrete-05_s100-(g000).jpg` → `g000` is a token, matched by `g`), and a manual `Ignore` entry also matches a letter with a glued strength number (`Ignore = g` drops `g025` / `g000`)

## 2026-10-25

### Fixes for incorrect or missing material connections
- **Builder full chain produced a dead ramp**: `_build_scalar_chain` created a bare `ramp` node without any `colorEntryList`, so its output was constant and a texture driving `vCoord` had no effect — while the build still reported success. `MaterialBuilder._configure_ramp()` now writes the configured stops (`builder_naming.json` → `ramp_stops`, default black→white), and the ramp→material connection uses `smart_connect` so a non-float target falls back to the ramp's `outColor`
- **CC direct + non-material downstream left the target channel unwired**: `cc.py` only connected `target_plug` in the `else` branch, so a CC that also drove a non-material node (layeredTexture/…) produced a material whose channel was empty while reporting `converted=True`. The target channel is now always wired explicitly, and `_external_cc_destinations` excludes it
- **The Full chain toggle was unclear about which channels it covers**: `_build_scalar_chain`'s `use_full_chain` is now required (a future omission fails at the call site) and applies to `specularRoughness` only — `metallic` and `opacity` are explicit direct passthroughs (`False`), since routing them through the ramp would only insert a meaningless remap node (opacity is even a color attribute on several renderers)
- **A failed ramp configuration is now part of the build result**: `_configure_ramp()` returns the failures (invalid or missing `ramp_stops`, failed stop writes) and `_build_scalar_chain` records them in `last_build_issues`, so the build is reported as `with_issues` (batch WARN + warning banner) instead of a silent success whose ramp output does not match the configuration

### Fixed (result semantics and transaction)
- **`summary["unwired"]` was always 0**: `summarize_results` classified wiring failures as plain failures before reaching the `unwired` branch, and `unwired` did not require an actual commit failure. `unwired` now means `total_sgs > 0 and wired == 0 and bool(sg_failures)` and is classified first
- **Rollback reported a false alarm**: `_restore_sg_wiring` restored every snapshot entry, so an SG that was never rewritten (its connect had failed) could fail to "restore" on a locked plug and set `restored=False`. Only SGs the commit actually touched are restored now
- **Partial-wiring diagnostics were discarded**: `ConversionResult.wired_before_rollback` records how many SGs were wired before the rollback; the batch log and the converter tab report it. `docs/AGENTS.md` now states that partial wiring is rolled back by design (rule 11) and `partially_wired` is a reserved model capability
- **`disconnectAttr` misuse**: `_restore_sg_wiring` passed one argument (Maya raises), and `_disconnect_upstream` passed `(dest, src)` in reverse order. Both use the documented `(source, destination)` order now; the fakes in `tests/test_converter.py` / `tests/test_cc_topology.py` were corrected to the real API signatures
- **CC driving a scalar channel always failed**: `cc.py` always connected the configured output (`outColor`, float3). It now prefers the output slot the source chain actually used (`outAlpha`) and falls back through `smart_connect`; `_cache` records that slot
- **`last_build_issues` leaked across materials**: reset moved to the first line of `_build()` (before any `raise`)
- **An incomplete SG snapshot no longer risks a half-wired scene**: `_snapshot_sg_wiring()` returns `(snapshot, unreadable)` and `_commit_shading_engines` aborts **before** rewiring when any slot could not be read (`reason = "failed to snapshot shading engine wiring"`, the unreadable slots are listed in `sg_failures`, the scene is left untouched and the result counts as `unwired`). The now-unreachable `_UNKNOWN_WIRING` sentinel and its restore branch were removed

### Fixed (reporting, config, UI, startup)
- **`NaN` was written silently**: non-finite floats are refused and reported as an `issue`
- **`TransferReport.ok` was always True**: `transfer_all` sets `ok = not critical`
- **Alpha Is Luminance on non-opacity channels was invisible**: enabling it now records an `issue`
- **Dead config keys removed**: `texture_channels.json:use_alpha` and `colorSpace.json:default` were never consumed; both were deleted rather than left as fake knobs
- **`ssOn` hardcoded**: moved to `VRayMtl.json` `material.builder_prerequisites`, consumed by the builder via `apply_prerequisite_dict()`
- **V-Ray SSS was not actually enabled**: the Builder never set `translucencyMode`, and `ssOn` does not exist on `VRayMtl`. The real attribute `sssOn` is the **Legacy SSS** switch (its AE label; the control is hidden in the default state) — not a generic SSS toggle, since turning it on hides/ignores `translucencyAmount`. `builder_prerequisites.subsurfaceColor` now enables the **new** SSS mode (`translucencyMode = 6`), so the Builder matches the Convert path; `sssOn` is left at its default off. Builder prerequisites are looked up per channel now (the hardcoded `subsurfaceColor` case is gone)
- **`MatchResult.stale` removed; `evidence_complete` now shown**: the Colorspace diagnostic column appends `[channel evidence incomplete]`
- **Batch Builder mis-detected channels when a set shares a channel-like suffix**: a texture set whose files all ended in e.g. `_METALNESS` was parsed as metallic maps across the board, and every file became its own material. `TextureScanner` now counts how many files each **alias token** appears in; an alias token shared by ≥60% of the files (in directories with ≥3 textures) is treated as a **set-wide suffix** — ignored for matching and stripped from the material name — and a numeric suffix glued to a channel token (`nrm16`, `rough4k`) now matches too. If ignoring the common tokens resolves no file at all (e.g. a directory holding only metallic maps) the scan falls back to the plain behaviour, and only alias tokens can be treated as common, so the asset name is never stripped
- **A duplicated channel picked its file by name order only**: the scanner now keeps the candidate with the **higher bit depth / resolution** (`NRM16` over `NRM`, `nrm4k` over `nrm`; standalone or glued suffixes, compared relatively so set-wide numbers cancel) and only falls back to the first file in name order on a tie. `_record_conflict()` always recomputes `dropped = candidates − kept`, so the UI shows the real outcome
- **The Batch Builder table painted every problem the same red**: `CONFLICT (kept)` is now amber (the file that is used), a dropped duplicate stays red and `UNPARSED` is grey-blue, with a legend line under the table explaining the three statuses
- **Colorspace reported a conflict for a whole texture set**: the name driver used a keyword every file of the set shares (`_METALNESS`) as evidence for each file, so `COL`/`SSS` files disagreed with the channel evidence (`raw` vs `srgb`) and stayed `CONFLICT`. `ColorSpaceMatcher.scan()` now computes the keywords shared by ≥60% of the file nodes of each **directory** (≥3 nodes) via the shared `TextureScanner.shared_keywords()` rule and passes them to `NameDriver.match(..., ignore_aliases=...)`; if that leaves **no** file node with filename evidence (e.g. a directory of only metallic maps) the scene is scanned again without the filter
- **Filename matching is now one shared implementation**: `core/filename_match.py` owns `normalize_stem` / `find_alias` / `quality_key` / `shared_keywords` and a `ChannelMatcher` that reports **every** channel a name matches (longest alias first); the Batch Builder scanner keeps only scanning, and `NameDriver` maps the matched channels to colorspace roles by their configured `type` (`color` → srgb, data → raw), deduplicating roles so two channels of one role are one conclusion while different roles stay `AMBIGUOUS`. Short aliases (`col`, `sss`, `nrm`, `disp`, `mask`, …) now count as filename evidence too — still only as complete tokens, so `school` never matches `col`. `ConfigLoader.get_filename_role_keywords()` was replaced by `get_texture_channels()`. `find_alias` now matches with a regex instead of a hand-written scanner — same results, ~1.5x faster, and an alias that itself contains an underscore (`base_color`) now matches `basecolor` too
- **`del exc` swallowed banner failures**: `show_warning_banner` / `show_result_banner` fall back to `report_terminal` (stderr) so the failure is observable
- **Log tab validation was unguarded**: it uses `set_enabled` (no `RuntimeError` on a destroyed button) and the busy state is now window-wide across all 6 tabs
- **`nodes=` snapshots were unbounded**: `_normalize_nodes` short-circuits already-normalized tuples and caps at `MAX_NODES` (50) with a `...(+N more)` marker
- **`_evict_for` degraded to O(n²)**: a scan cursor avoids re-walking known-critical records
- **Startup hint buried by a traceback**: `main.py` no longer imports `ui.main_window` when the project root cannot be resolved
- **Symlinked roots not recognised**: module ownership checks use `os.path.realpath`
- **Displacement / config / bump cleanups**: `DisplacementConverter.convert()` documented as a non-transactional convenience entry point; `attr_map` no longer absorbs `displacement` section meta keys; `_collect` collects a shared bump/normal node once; the unreachable `_detect_bn_modes` path branch was removed; nested conversions log a WARN; the material output attribute is configurable (`material.output`, default `outColor`); `_restore_shared_source_chain` limits its query to destinations; `_TRACE_SKIP_NODES` matches texture source nodes by type; `_record_conflict` drops the ambiguous `new` field; `_StateItem.__lt__` and the state lookup are defensive; the Colorspace table is capped at `MAX_TABLE_ROWS`; `colorSpace.json:commonAttributeRoles` no longer duplicates renderer attribute names

### Changed (guard script)
- `scripts/check_no_silent_pass.py` is now an **AST structural check**: every `except` handler must log, raise, call `report_terminal`, or carry an explicit `# noqa: silent-fallback <reason>` marker; `print` / `cmds.warning` are detected via AST

### Tests
- Pure suite: **340 passed** (was 289). New coverage: CC topology, ramp / full chain, ramp-config failures, commit semantics, snapshot abort, builder prerequisites, V-Ray SSS switches, shared filename matching, underscore-aware alias matching, texture-set common tokens, duplicate-channel priority, Batch Builder table colours, colorspace set-wide keywords, node cap, eviction, banner fallback
- mayapy suite: **92 passed, 3 skipped** (was 88). New: target-side CC assertion, outAlpha scalar channel, ramp responds to `vCoord`, full chain applies to roughness only, V-Ray SSS switches

### Known limitations and follow-ups
- **Full chain scope**: the `Full chain` toggle applies to `specularRoughness` only; `metallic` / `opacity` are always direct passthroughs (by design)
- **CC driving a scalar channel**: if the *target* renderer's CC node has no `outAlpha` (e.g. `RedshiftColorCorrection`), the channel cannot be represented and the conversion still fails critically
- **`partially_wired`** is a reserved model capability: because a failed SG commit rolls back (rule 11), `wired` is only `0` or `total_sgs`; the pre-rollback count is reported through `wired_before_rollback`
- **Symlinked project roots** (`os.path.realpath` handling) were not exercised here (creating a symlink needs privileges on Windows)
- **GUI-only paths** (cross-tab re-entrancy, window teardown, very large Colorspace tables) are covered by code-path analysis plus unit tests, not by an end-to-end GUI run
- **`nodes=` memory figures** were measured with `tracemalloc` (pure Python), not from a live Maya scene

## 2026-10-18

### Fixed (trustworthy success reporting)
- **Displacement failures were reported as success**: `DisplacementConverter._create_node` only logged a warning when the texture connection or the scale write failed, then still returned a node. It is now split into `prepare()` (create + validate output + write scale, no SG changes) and `apply()` (commit), returning `TransferOutcome`: node creation, texture connection, missing output and source read failures are **critical**, an unwritable scale is an `issue`, and "no source displacement" is no longer confused with "the source data could not be read"
- **Builder dropped prerequisite failures**: `apply_prerequisites()` now returns `PrerequisiteOutcome(ok, failures)` (`__bool__` keeps old call sites working); `MaterialBuilder._build()` records the concrete failures in `last_build_issues` and raises, and `BatchBuilder` stores them in `BuildResult.failures` instead of producing `built=True` with no warning
- **Legacy Normal P2D failures were hidden**: a failed `_create_place2d` is now critical (no more "skip UV wiring and report success"); materialized `file` nodes get an `mcEmbeddedSource` tag, and reuse requires either a matching tag with a complete (or repairable) UV chain, or — for legacy untagged nodes — matching name, path **and** a complete UV chain. A manually created same-name file is no longer reused
- **Partially wired shading engines were missing from the banner**: `show_result_banner()` gains `partial` (`failed > partial > with_issues > success`) and the converter tab passes `summary["partial_wired"]`
- **Alpha Is Luminance probing flooded the log buffer**: `_fix_alpha_luminance` logged one `No alpha source traced for <plug>` DEBUG per mapped attribute (~30 per material, and the same target plug was re-walked when several common attrs share it). Probes are now deduplicated per target plug, the per-attribute messages collapse into one summary DEBUG per material (`no alpha source on N checked plug(s)`), and only a real hit logs `Alpha source found` / `Enabled Alpha Is Luminance` (the enable list is deduplicated too)

### Fixed (scene consistency)
- **Displacement committed before the surface shader**: `core/converter.py` now commits transactionally — `_snapshot_sg_wiring()` records each SG's surface/displacement upstream, then the commit runs surface first and displacement second; any failure calls `_restore_sg_wiring()`, sets `result.restored` / `result.sg_failures` and keeps `converted` False. An unreadable snapshot is stored as `_UNKNOWN_WIRING` and never guessed (it is reported as an ERROR); a slot that was never committed is not disconnected
- **Shared CC chains bypassed intermediate nodes**: `cc.py` branches on topology — `direct` (CC on the material) keeps the previous shared-source handling; `single_hop` (CC → layeredTexture/ramp → material) **copies the intermediate node**, feeds the copy with the new CC and connects the copy to the target material, leaving the source graph untouched; `unsupported` (multi-hop) creates nothing, rewrites nothing and is reported in `unsupported/issues`. The `attribute.py` branch that connected the intermediate node straight to the target material is gone
- **UI batch runs could re-enter**: new `ui/operation_state.py:OperationGuard` (Qt-free) rejects re-entry and unlocks in `finally`; `ui/main_window.py:_set_busy()` disables the submit widgets through `ui/widgets.py:set_enabled()`; progress callbacks degrade to DEBUG when the window was destroyed

### Added (semantics and interaction)
- **Normal-space preservation**: the maya/redshift/vray `normal` sections gain `normal_space` (`{"tangent": 1, "object": 2}`); `NodeMapping` gains `supported_spaces` / `space_for_value()` / `mode_value_for_space()`. The collector carries `normal_space`, the writer uses the source space, and a target that cannot express it gets an `issue` instead of a silent default. `bump.py` / `reuse_existing()` now return `TransferOutcome`
- **Texture conflicts are visible**: scan conflicts gain `kept` / `candidates` / `dropped` and the result gains `conflict_materials`; the Batch Builder table renders `CONFLICT` / `CONFLICT (kept)` rows, offers a `Skip Materials With Conflicts` toggle and annotates the Materials to Build list
- **Startup no longer depends on `__file__`**: `main.py` resolves the project root from `__file__` only when that directory really is this project, then falls back to `sys.path`; when both fail it writes to stderr and skips the takeover instead of silently using a wrong root
- **Colorspace evidence completeness**: `ChannelDriver.trace_channel_targets()` returns `TraceResult` (`complete`/`truncated`/`depth_limited`/`errors`) and `MatchResult` gains `evidence_complete`; a channel-only match resting on a truncated trace becomes `AMBIGUOUS`; `apply_matched(..., revalidate=True)` re-matches before writing and reports stale rows in `stale` without applying them; the name driver now uses the same token/boundary matching as the scanner

### Added (engineering and performance)
- **Unified channel outcomes**: `core/results.py` gains `TransferOutcome` (`ok`/`issues`/`critical`/`unsupported`) and `TransferReport` derives from it; `ConversionResult` gains `sg_failures`/`restored`, `BuildResult` gains `failures`
- **Offline config validation**: new `core/config_schema.py` (pure Python) checks required fields/types, duplicate `node_type`, section shapes, `prerequisites`/`invert`, paired `is_normal`/`is_normal_value`, `normal_space` values, `extra_nodes`, cross references and `builder_naming` array lengths; `ConfigValidator.validate_all()` runs it before the Maya checks; `ConfigLoader` loads files in sorted order, keeps the first duplicate `node_type` and logs an ERROR, and `MaterialConfig` logs and skips non-object sections
- **Batch-scoped scene indexes**: `BumpConverter.reset_index()` owns the `file` / bump-normal indexes (lifetime = one batch or one standalone conversion, driven by `MaterialConverter._in_batch`), so `_find_bn_node` / `_find_existing_embedded_file` stop re-scanning the scene; `TextureScanner` compiles and sorts its alias table once
- **Test matrix**: CI stays on Ubuntu + Python 3.11 + PySide6 (single platform, no multi-OS matrix) and installs from `requirements-dev.txt`; the mayapy suite prints `support.describe_environment()`; new `tests/mayapy/test_perf_baseline.py` records `cmds` call counts and timings

### Tests
- New pure-suite files: `test_displacement_converter.py`, `test_bump_legacy.py`, `test_bump_converter.py`, `test_cc_topology.py`, `test_busy_guard.py`, `test_config_schema.py`, `test_main_entry.py`; extended `test_converter.py` (commit/rollback), `test_conversion_results.py`, `test_feedback.py`, `test_material_builder.py`, `test_batch_builder.py`, `test_colorspace.py`, `test_texture_scanner.py`, `test_config_loader.py`. Pure suite: **285 passed**
- mayapy additions: displacement failure injection, legacy P2D failure/repair/manual file, normal space preservation and Arnold reporting, copied shared layeredTexture, multi-hop reporting, save/reopen wiring assertions, performance baseline. mayapy suite: **88 passed, 3 skipped** (Maya 2024 + mtoa/redshift4maya/vrayformaya/lookdevKit)

### Documentation
- `docs/AGENTS.md`, `docs/CONVERSION_SPEC.md` / `_zh` (3.6 topology + copy strategy), `docs/CONFIG_GUIDE.md` / `_zh` (`normal_space`), `README.md` / `docs/README_zh.md`, `tests/README.md`
## 2026-10-16

### Added
- **Legacy Redshift Normal Map node (`RedshiftNormalMap`) compatibility**: besides `RedshiftBumpMap`, Redshift ships a deprecated `RedshiftNormalMap` (texture path embedded in `tex0`, output `outDisplacementVector`). `redshift.normal` in `config/bumpNormal.json` gains an `extra_nodes` declaration; `core/config_loader.py` gains `NodeMapping.path` and `BumpNormalConfig.normal_extras`, and `get_all_bn_types()` / `find_bn_renderer()` now cover the type
- Conversion collection (`core/converters/bump.py`): an embedded-path node is read via `path` → the legacy node's existing `place2dTexture` is reused (or `p2d_{node}` is created) → a `file` node (`tex_{node}`) is built → `file.<file_source>` becomes the generic `input_plug`, with **`_do_convert` / `_convert_to_node` / `_convert_to_material` unchanged**; `file_source` is inherited from the merged normal section, an empty `tex0` is treated as a skip, and repeated collection/conversion reuses the matching file node
- Same-renderer reuse (`reuse_existing`): resolves the source node's real `output` (the legacy node uses `outDisplacementVector`) when reconnecting; standard/shared types behave exactly as before
- P2D connection definition (`P2D_ATTRS` / `P2D_CONNECTIONS`) moved to `core/node_utils.py` as the single source, shared by `MaterialBuilder.make_tex` and the bump converter; the Builder keeps `ctx.connect(quiet=True)`'s raise-on-failure semantics
- Config validation (`core/config_validator.py`): iterates `normal.extra_nodes` and checks `node_type` / `path` / `output` / `scale` with temporary nodes; `file_source` reuses the existing file-node check

### Fixed
- **Legacy texture materialization failures were silently treated as success/skip**: `core/converters/bump.py`'s `_build_file_from_path` only logged WARN and still returned the node when writing `fileTextureName` failed or any `place2dTexture -> file` connection failed, so the target material received an incomplete normal chain while the conversion still reported success. Critical failures now return `(None, False)`: `_collect_embedded_path_node` / `_collect_node` / `_collect` propagate an `ok` flag and `convert()` logs ERROR and returns False (counted as failed); file/p2d nodes created before the failure are left in the scene (never deleted)

### Tests
- `tests/test_config_loader.py` gains `extra_nodes` parsing, `file_source` inheritance and missing-`node_type` robustness cases
- `tests/mayapy/test_conversion_bump_normal_live.py` gains legacy cases: to Arnold, to V-Ray, P2D reuse/creation, empty-path skip, same-renderer reconnect, no duplicate file on repeat, materialization-failure counted as failed, and p2d-connection-failure counted as failed

### Docs
- `docs/AGENTS.md` / `docs/CONFIG_GUIDE_zh.md` / `docs/CONFIG_GUIDE.md`: bumpNormal schema gains the `path` field and a `normal.extra_nodes` note (including the untransferred attributes and color-space limitation)
- `docs/CONVERSION_SPEC_zh.md` / `docs/CONVERSION_SPEC.md`: new section 2.7 on legacy Redshift Normal Map compatibility

## 2026-10-06

### Fixed
- **`alphaIsLuminance` auto-tracing could jump across material networks onto the wrong texture**: `core/converters/attribute.py:_trace_alpha_plug` called `cmds.listConnections(start, plugs=True, source=True)` without `destination=False`, so node-level recursion also picked up `*.message` / `defaultRenderUtilityList` registry wiring and downstream plugs as if they were upstream; the trace could then leave the current network and enable `alphaIsLuminance` on an unrelated file (more likely now that conversion inserts `reverse` nodes). Adding `destination=False` restricts the walk to genuine upstream plugs
- **Builder-built V-Ray normal materials were actually bump**: `core/material_builder.py:_build_bump_normal`'s material-attribute branch never set the mode attribute (`bumpMapType`), so `channel_options={"normal_bump": {"mode": "normal"}}` still produced bump (value 0) for V-Ray. It now mirrors the node branch
- **A failed ShadingEngine enumeration was silently treated as a floating material**: `core/converter.py:_find_shading_engines` returned `[]` when `cmds.listConnections` raised, indistinguishable from "no shading engine" → `total_sgs=0`, `unwired` always False and `summarize_results` counted it as converted, while the scene still rendered the old material (displacement was silently skipped too). Enumeration now happens **before** the target material is created and a failure logs ERROR, sets `reason` and **aborts the conversion** (`created`/`converted` both False → counted as failed)
- **Channel-level internal failures were silently reported as success**: `cc.transfer` had no return value, `_transfer_one`'s CC branch returned `True` unconditionally, `bump`/`displacement` connect failures only logged WARN yet still wrote "converted", and `apply_prerequisites` failures were ignored. Failures are now classified: **critical** (prerequisites, CC chains, bump/normal, displacement) set `reason` + `converted=False` (counted as failed, conversion aborts); **non-critical** channel failures (single attribute / emission / alphaIsLuminance / reverse) go into the new `ConversionResult.issues` (`converted` stays True, summarized as `with_issues` and logged WARN); Builder per-channel failures go into `BuildResult.issues`
- **Redshift / V-Ray object-space normals were misdetected as bump**: `redshift.normal.is_normal_value` and `vray.normal.is_normal_value` in `config/bumpNormal.json` changed from `1` to `[1, 2]` (aligned with Maya `bumpInterp`; `inputType`/`bumpMapType` = 2 is the object-space normal). The Builder still writes the first element (1, tangent). Docs `CONFIG_GUIDE*.md` / `docs/AGENTS.md` / `CONVERSION_SPEC*.md` corrected (they contradicted each other before)
- **`get_materials_from_selection` matched far too much**: an `outColor` existence check also matched `file` / `layeredTexture` / `ramp`, so selecting one and converting always failed with "unknown source material type". It now uses `cmds.ls(selection, materials=True)` while keeping the shape→SG fallback
- **Non-V-Ray -> VRayMtl left `translucencyMode` off, so SSS parameters had no effect**: the `subsurface` section of `config/material/VRayMtl.json` gains an attribute-level prerequisite — while transferring `subsurfaceWeight`, `translucencyMode = 6` (SSS) is set first; otherwise `translucencyAmount` / `translucencyColor` are transferred but ignored (same class of omission as `useRoughness`). A source weight of 0 transfers `translucencyAmount = 0`, so there is no visible change
- **Manual Material Builder builds had no undo chunk**: `MaterialBuilder.build` now wraps `undoInfo` open/close around the real `_build` implementation, so a single build undoes in one step; BatchBuilder's existing outer chunk merges with the nested one (a batch stays one step)
- **A corrupt config JSON at startup raised with no window**: `ui/main_window.py:show()` now catches `MainWindow()` construction errors, logs ERROR, shows a best-effort error dialog and **re-raises** (never swallows)
- **Transfer-failure log level contradicted the result**: missing target plug / unsupported value type are logged as `WARN` (they are recorded as `issues`), and `transfer_all` emits one summary WARN with `nodes` listing issues/critical
- **The mayapy matrix silently `continue`d on a missing target attribute**: `test_conversion_matrix_live.py` now asserts the target plug exists (missing => test failure)

### Tests
- `tests/test_attribute_converter.py` gains `test_trace_alpha_plug_follows_only_upstream`: a fake graph where a source=True-only query would wander to `otherFile` while the upstream-only walk must resolve `realFile`

### Tests (new mayapy integration suite)
- New Maya integration harness: `pytest.ini` (`--ignore=tests/mayapy`; the pure suite still runs in CI), `tests/support.py` (`maya.standalone` bootstrap, fresh scene per test, loads the renderer plugins available on the machine, material/value helpers, data-driven material pairs), `tests/mayapy/__init__.py`, `tests/README.md`
- First mayapy cases (local `mayapy -m unittest discover -s tests/mayapy -t tests -v`): `test_config_validator_live.py` (real-node `validate_all` **0 ERROR / 0 WARN**, incl. `invert`), `test_node_utils_live.py` (identify/create/CC/collect/selection), `test_conversion_matrix_live.py` (**all available cross-material conversions** × every mapped common attribute)
- Missing renderer plugins are filtered generically (not Redshift-specific); the matrix widens automatically once installed. The mayapy suite is not part of CI
- Second batch of mayapy cases: `test_cc_conversion_live.py` (CC convert / reuse / source-chain restore), `test_conversion_texture_live.py` (texture-driven connections + `reverse` wiring), `test_conversion_complex_live.py` (Builder-built chains), `test_conversion_bump_normal_live.py` (bump/normal both ways across renderers), `test_conversion_special_live.py` (glossiness inversion / black-zero / V-Ray emission / same-renderer reuse), `test_conversion_alpha_luminance_live.py` (enable / exempt / cross-network regression), `test_conversion_displacement_live.py` (sentinel no-op; real node pending Redshift), `test_converter_flow_live.py` (result semantics / batch / progress / failure isolation)
- Third batch of mayapy cases: `test_prerequisites_live.py`, `test_builder_context_live.py`, `test_material_builder_live.py` (all channels × renderers, full/simple, QSS, prereqs), `test_batch_builder_live.py`, `test_colorspace_live.py` (generic assertions that follow the OCIO config), `test_node_tools_live.py`, `test_scene_roundtrip_live.py`
- `pytest.ini` is no longer ignored by `.gitignore` and is now tracked; CI collects only the pure suite (it previously also collected the skipped `tests/mayapy` cases). Added a single-step undo case for `MaterialBuilder.build`

### Docs
- `README.md` / `docs/README_zh.md`: structure tree and Development section now list `tests/mayapy/`, `pytest.ini` and the mayapy run command
- `docs/AGENTS.md`: new "tests" note (pure suite in CI / mayapy local, two-halves layout)
- `docs/CONFIG_GUIDE_zh.md` / `docs/CONFIG_GUIDE.md`: functional-regression section and the new-material checklist mention the mayapy suite
- `docs/CONVERSION_SPEC_zh.md` / `docs/CONVERSION_SPEC.md`: note that negative anisotropy cannot be mapped onto unsigned targets (Arnold / RedshiftOpenPBR) and is recorded as an issue, and that rotation is not converted; bump/normal mode detection now mentions the object-space normal; the 1.5 prerequisite table gains VRayMtl (subsurface) -> `translucencyMode` = `6`

### Verification
- With `mtoa` / `vrayformaya` / `lookdevKit` / `redshift4maya` all installed, the full mayapy suite runs `mayapy -m unittest discover -s tests/mayapy -t tests -v` → **56 passed, 0 skipped** (all 6 material types × 30 cross-material pairs, including bump/normal, CC, displacement, alphaIsLuminance and same-renderer reuse); pure suite 192 passed

## 2026-10-05

### Fixed
- **Roughness was inverted when the source V-Ray material was in glossiness mode (`useRoughness=0`)**: `config/material/VRayMtl.json` gains a `material.invert` declaration — `reflectionGlossiness` / `coatGlossiness` / `sheenGlossiness` (mapped to `specularRoughness` / `coatRoughness` / `fuzzRoughness`) are inverted as `1 - x` when the source toggle is in glossiness mode. Scalar values are inverted in place; texture / CC chains get a Maya `reverse` node inserted on the edge into the target plug (the source network is untouched and `alphaIsLuminance` tracing passes through the node). `roughness` (`roughnessAmount`, the diffuse roughness) is a genuine roughness and is not inverted

### Refactor
- `MaterialConverter._resolve_inverted_attrs()` resolves the common attributes to invert from the source config's `material.invert` (a failed toggle read falls back conservatively to inversion and logs WARN); `AttributeConverter.transfer_all()` / `_transfer_one()` gain an `invert` path with no renderer-specific attribute names in code — renderer semantics stay in JSON
- `ConfigValidator` now validates the spelling of attributes referenced by `material.invert` (same layer as prerequisites)
- Extended result model with `issues`/`with_issues`: `ConversionResult`/`BuildResult` gain `issues` (non-critical channel failures); `prerequisites.apply_prerequisites`/`apply_attr_prerequisites`, `cc.transfer`, `bump.convert`/`reuse_existing`, `displacement.convert` return success; `attribute.transfer_all` returns `TransferReport(issues, critical)`; `material_builder` records `last_build_issues`; `summarize_results`/`summarize_build_results` add a `with_issues` counter; `convert_all`/`build_all` log a `with_issues` WARN
- **UI surfaces non-critical channel failures**: `ui/feedback.py` gains `show_warning_banner` and `qt_maya_logger` honours `self._last_operation_warnings` (>0 shows a warning banner + WARN instead of Success); `converter_tab`/`builder_tab`/`batch_builder_tab` summarize `has_issues` and warn (with `nodes` for right-click selection)
- **Hard conversion / build failures now surface too**: `ConverterTab` / `BatchBuilderTab` summarize with `summarize_results` / `summarize_build_results` — `failed` shows a **red warning banner** + ERROR log with `nodes` (previously only core logging, no UI cue), `with_issues` an orange banner, all-clear a green banner; unified through `ui/feedback.py:show_result_banner` (best-effort)

### Docs
- `docs/CONFIG_GUIDE_zh.md` / `docs/CONFIG_GUIDE.md`: documented the `invert` field
- `docs/CONVERSION_SPEC_zh.md` / `docs/CONVERSION_SPEC.md`: mapping table and value-transfer rules note the glossiness→roughness inversion
- `docs/AGENTS.md`: updated `attribute.py` / `converter.py` responsibilities and the config field
- `README.md` / `docs/README_zh.md`: Converter feature list notes the semantic inversion

### Tests
- New `tests/test_converter.py` (inversion-set resolution); `tests/test_config_loader.py` / `tests/test_attribute_converter.py` cover `invert` parsing plus scalar/connection inversion

### Verification
- Ran `ConfigValidator` in Maya 2024 (mayapy standalone with `mtoa` / `vrayformaya` / `lookdevKit` loaded): 177 checks, **0 ERROR / 0 WARN** (7 SKIPs are the not-installed Redshift group)
- Live V-Ray ↔ Arnold conversions: values inverted as `1 - x` in glossiness mode and left alone in roughness mode; texture connections and full Builder chains (file→ramp) get the `reverse` node inserted on the target edge with the source chain reused; Arnold → V-Ray forces `useRoughness=1`

## 2026-10-04

### Fixed
- **CI no longer hangs for six hours on a blocking dialog**: `tests/test_feedback.py::test_show_error_dialog_uses_none_parent` now monkeypatches `feedback.QtWidgets` directly; since `7b971d9` moved `from ui import QtWidgets` to the top of `ui/feedback.py`, replacing `sys.modules["ui"]` no longer reached the bound reference, so the test invoked a real modal `QMessageBox.critical` that blocked forever under `QT_QPA_PLATFORM=offscreen` and was cancelled at the 6h job limit

### CI
- `.github/workflows/test.yml`: added a job-level `timeout-minutes: 15` and `pytest-timeout` (`--timeout=120`), so a hung test fails within two minutes instead of burning the entire 6h cap

## 2026-09-11

### Fixed
- **Startup no longer fails when another flat-layout tool owns `core` / `ui`**: the take-over in `main.py` now evicts the foreign top-level modules **and their cached submodules**; previously only the top-level names were removed, so a stale foreign `core.results` (e.g. left by Batch Attribute Editor) shadowed this project's import and aborted the launch with `ImportError: cannot import name 'ConversionResult'`

### Refactored
- `main.py` startup hardening: the project root is always moved to the front of `sys.path` (not only inserted when missing) and every foreign module under `core` / `ui` / `main` is released before the project's own imports run; the path check is inlined (`_owned_by_root`) because importing `core.module_reload` for it is exactly what a foreign `core` would break
- Runtime deferred imports moved to module top (eliminates late imports that could resolve into another tool's package after a take-over): `ui/feedback.py` (`from ui import QtWidgets`), `core/builder_context.py` (`ConfigLoader`; also drops the local `sys.path` hack), `core/material_builder.py` (`apply_prerequisites`)

### Documentation
- `README.md` / `docs/README_zh.md`: added a UI preview screenshot (`docs/images/*.webp`) to each of the six feature sections, and listed the new `docs/images/` folder in the project tree
- `docs/AGENTS.md`: module handling on reload now documents the two-step take-over (foreign top-level + cached submodules) and coexistence with other flat-layout tools (e.g. Batch Attribute Editor)
- `README.md` / `docs/README_zh.md`: added a "co-existence-safe startup" design principle

## 2026-09-10

### Fixed
- `ColorSpaceMatcher.ignore_color_space_file_rules()` now wraps its per-node `setAttr` loop in a single undo chunk (`core/colorspace.py`), matching `_set_colorspaces()`; the Colorspace tab's "Set ignoreColorSpaceFileRules on All File Nodes" is now a single undo step

### Refactored
- **Batch Builder batch orchestration moved into core**: added `BatchBuilder.build_all(materials, ..., on_progress=...)` (`core/batch_builder.py`) — undo chunk, per-material failure isolation (`_build_one_safe`, errors logged without aborting the batch), progress-callback protection and batch summary logging now live in core; `BatchBuilderTab._build_materials` keeps only selection filtering, the progress bar and result presentation, and no longer calls `cmds.undoInfo` directly
- Added the pure-stdlib result model `BuildResult` + `summarize_build_results()` (`core/results.py`), alongside `ConversionResult`, shared by core and UI
- **Colorspace matcher API no longer depends on UI row dicts**: `ColorSpaceMatcher.apply_matched()` now accepts `MatchResult` entries (the `scan()` return value); `ColorspaceTab` caches scan results and drives selection / apply / status counts directly from `MatchResult`, storing the result object in the table's UserRole
- **Shared ConfigLoader instance**: `ConverterWindow` creates the single `ConfigLoader` and injects it into `BuilderContext` / `ConverterTab` / `ColorspaceTab`; `MaterialBuilder` / `MaterialConverter` / `ColorSpaceMatcher` accept injected config (defaults unchanged), avoiding repeated JSON loads per tab
- Target material combo population deduplicated into `ui/widgets.py:populate_material_targets()` (shared by Converter / Builder / Batch Builder)
- `MaterialBuilder.build()` dropped the redundant `use_nrm` / `use_disp` parameters: normal/bump mode is derived from `channel_options` (default normal) and displacement from `input_paths` containing `displacementTexture`; the UI no longer recomputes them
- Removed duplicate scan summary / conflict warning logs from `BatchBuilderTab._scan_directory` (`TextureScanner` already logs them)
- Moved `Create File From P2D` from Material Builder to Node Tools (new `Texture Tools` group); feedback now follows the Node Tools logging style (no dialog/banner), behavior otherwise unchanged
- `NodeToolsTab` now accepts an optional injected `ConfigLoader` (`ConverterWindow` passes the shared instance), completing the single-loader policy; a self-created `ConfigLoader()` remains the fallback when none is injected
- Batch start/finish logs are now emitted only from core (`MaterialConverter.convert_all` / `BatchBuilder.build_all`); `ConverterTab` and `BatchBuilderTab` no longer duplicate them (`--- Converting to ... ---`, `--- DONE: ... ---`, `--- Batch build started / finished ... ---` removed)

### Renamed
- Main window module renamed for accuracy: `ui/converter_ui.py` → `ui/main_window.py`, class `ConverterWindow` → `MainWindow`, window objectName `pbrConverterWindow` → `materialConvertWindow` (the window now hosts 6 tabs, so the old "converter" naming was misleading); `main.py` import updated, shelf launch command unchanged. Windows created by older versions are not auto-closed on reload after this rename — close them manually once

### Added
- Tests: `build_all` cases in `test_batch_builder.py` (result order, undo wrapping, failure isolation, callback exception never aborts, empty batch), `summarize_build_results` cases in `test_conversion_results.py`, core `apply_matched` cases in `test_colorspace.py` (only MATCHED applied / failures reported), injected-loader case in `test_builder_context.py`, injected-config case for `NodeToolsTab` in `test_colorspace_tab.py`

### Documentation
- `README.md` / `docs/README_zh.md`: project-structure tree synced with the codebase — added `core/results.py`, `core/module_reload.py`, `ui/feedback.py`, `ui/widgets.py`, `ui/log_panel.py` (zh version), `tests/`, `scripts/check_no_silent_pass.py`, `.github/workflows/test.yml`
- `docs/AGENTS.md`: corrected the ConfigLoader injection targets (now incl. `NodeToolsTab`), the tab name (`Builder` → `Material Builder`) and the progress-throttle description (every 5 materials incl. the last; removed stale "or 150ms")
- `docs/CONVERSION_SPEC.md` / `docs/CONVERSION_SPEC_zh.md`: the batch-conversion section now documents `partial_wired` semantics (wired to only some SGs = still converted, batch summary warns)
- `README.md` / `docs/README_zh.md`: added a Development section (pytest command + CI guard script)

## 2026-09-07

### Refactored
- **Colorspace moved out of Node Tools into a dedicated tab**: `Node Tools` dropped all colorspace UI and actions (Set File Color Space / Auto Match Selected / Color Management), keeping only Select Nodes and Rename Shading Engine; the sole colorspace entry point moved to the new **Colorspace** tab (`ui/tabs/colorspace_tab.py`), with the `ignoreColorSpaceFileRules` tool migrated along
- **Main window tab order updated**: Converter → Material Builder → Batch Builder → **Colorspace** → Node Tools → Log (Colorspace is the 4th tab)
- **Further centralized Colorspace responsibilities**: `ColorspaceTab` now only handles presentation, table selection, and interaction; scene scanning, automatic/manual color-space assignment, `ignoreColorSpaceFileRules`, and undo handling are centralized in `ColorSpaceMatcher`, with unified applied / failed / skipped results

### Added
- Single matcher core `core/colorspace.py`: `NameDriver` (filename keywords from `config/texture_channels.json`) + `ChannelDriver` (BFS downstream channel tracing, keeping the depth/budget traversal guards and material cache) + `ColorSpaceResolver` (role → alias → actual Maya colorspace, available spaces cached until Refresh) + `ColorSpaceMatcher` (`MATCHED`/`CONFLICT`/`AMBIGUOUS`/`UNMATCHED`/`INVALID` five states + prematch prediction + diagnostic); configuration still has a single source of truth, `colorSpace.json` / `texture_channels.json`, with no second rule set introduced
- Colorspace tab: scene file-node list (File Node / File Path / Colorspace / Prematch / Diagnostic — the state word is merged into the Diagnostic column and sorted by severity, dropping the separate State column), Refresh (evaluates only, does not modify the scene), Apply Selected / Apply All Matched (applies `MATCHED` only, wrapped in an undo chunk), Manual Colorspace Assignment (Maya's actual input spaces), row selection synced with Maya node selection
- Stricter behavior (per the documentation): multiple role hits inside a Name/Channel driver are explicitly flagged `AMBIGUOUS` (no longer silently taking the first); no match no longer falls back to the default `raw` (`UNMATCHED` is not auto-applied); a role that cannot be resolved to a real Maya colorspace is `INVALID`, with no silent fallback
- Tests: `tests/test_colorspace.py` (drivers / matcher / resolver, including the BFS budget and skip cases migrated from `test_node_tools_trace.py`), `tests/test_colorspace_tab.py` (UI integration: Refresh does not modify the scene, Apply only touches `MATCHED`, Manual takes effect, old colorspace UI removed from Node Tools)

## 2026-09-06

### Fixed
- **SG connection failures are no longer silently counted as success**: `MaterialConverter.convert()` now returns a structured `ConversionResult` (`created` / `converted` / `wired` / `total_sgs` / `skipped` / `reason`); a material that was created but whose **every** shadingEngine wire failed counts as failed (unwired) — never reported as success while the scene still renders the old material
- **Displacement converted per shadingEngine**: when a material has multiple SGs, only the first is no longer processed (previously `node_utils.get_shading_engine()` took only the first SG, causing missing/mismatched displacement on some models); SGs with identical source displacement (texture plug + scale) reuse the same target displacement node
- `core/module_reload.py` passes the CI guard: the `is_project_module` check is exception-free (`isinstance` checks instead of a bare `except Exception:`), no longer triggering `scripts/check_no_silent_pass.py`

### Changed
- `convert_all(..., on_progress=...)` gained an optional per-material progress callback (core has no Qt dependency); the Converter tab injects a throttled callback that advances the progress bar and calls `processEvents()` live during the batch instead of jumping once after everything finishes
- Result model extracted into the pure module `core/results.py` (`ConversionResult` + `summarize_results`), shared by core and UI and unit-testable without Maya
- `main.py` startup module cleanup now decides by physical file path (`core/module_reload.py`) instead of deleting by `core`/`ui` name prefix, avoiding collateral damage to same-named tool packages in the same Maya session; `node_utils.get_shading_engine()` (the take-the-first-SG anti-pattern) removed

### Added
- Tests: `tests/test_conversion_results.py` (result classification semantics: unwired / partial_wired / SG-less floating materials, etc.), `tests/test_module_reload.py` (path cleanup deletes only this project's modules)

## 2026-08-30

### Fixed
- Secondary exception in the error-handling chain when a Builder operation failed: `qt_maya_logger` passed a non-QWidget `BuilderTab` instance to `QMessageBox.critical(parent, ...)`, which necessarily raised `TypeError` and escaped before the re-raise — masking the original traceback and breaking both log and dialog feedback
- Error feedback refactored to be best-effort: a failure in any of logger / dialog / banner no longer changes business control flow — a logger failure falls back to stderr (`_report_terminal`, independent of logger/UI/Maya), a dialog failure is recorded as WARN; all paths still re-raise the original exception. START / SUCCESS logs and the `inViewMessage` banner are protected the same way

### Refactored
- `qt_maya_logger` moved from `core/builder_context.py` to `ui/feedback.py` (operation feedback is a UI-layer responsibility): `core.builder_context` is back to zero UI dependencies and can be imported standalone in a UI/PySide-less environment (guard test added)
- `QMessageBox.critical` parent changed to `None`, removing the implicit dependency on the caller instance type
- Tests added: `tests/test_builder_context.py` (8) and `tests/test_feedback.py` (9, full error-chain paths: business exception / dialog failure / logger failure / START and success-path feedback failure)

## 2026-08-25

### Added
- 61 new unit tests (110 total, no Maya required): `config_loader` spec rules and common-section merging, `texture_scanner` alias matching (short-token only, underscore-skipping with boundary checks, long-alias priority), `node_utils` hue offset conversion across renderers and `smart_connect` fallback chain, `config_validator` plugin-failure SKIP behavior and cleanup, `attribute` converter float broadcast / color first-channel fallback / black-color zeroing, `batch_builder` channel mapping, and `MaterialBuilder` silence regression tests
- Single-consumer `Logger.drain(after_seq)` API: returns new records plus the seqs evicted since the previous drain (`evicted_seqs`); when the caller is more than one full buffer behind it returns `reset=True` with a full snapshot for wholesale resync
- `LogModel.replace_records()` / `remove_by_seqs()`: the UI log model now mirrors the logger ring buffer exactly instead of keeping stale rows already evicted by critical-record replacement
- Structured log nodes: `LogRecord.nodes` carries selectable Maya node names attached at log time; Log rows with nodes can right-click `Select Node(s)` in the Log tab

### Changed
- `MaterialBuilder` no longer logs `DEBUG` "not in input paths, skipped" for channels absent from the input texture set — a normal per-build branch, not an event worth surfacing; `SKIP` logs for missing config mappings (e.g. no target attribute mapping) are kept
- LogViewer switched from `Logger.poll()` to `Logger.drain()`: rows evicted from the ring buffer are removed from the table via proper Qt model signals; wholesale replace on reset
- Level filter checkboxes unified into a single `_LEVEL_UI` config table (label/color/default checked); OK and Debug remain unchecked by default
- "Copy" now includes a timestamp, source context key/values and level per line
- `node_utils.identify_node_type()` / `create_cc_node()` / `create_target_material()` accept an optional injected `logger`; converter/bump/cc callers pass their instance logger instead of falling back to the global one
- `MaterialBuilder` p2d → file connections use `BuilderContext.connect(..., quiet=True)` and one aggregate DEBUG per file node instead of one DEBUG per connection

### Fixed
- `node_utils.node_name_from_plug()` crashed with `AttributeError` when handed `None` (reached via the `smart_connect` empty-plug warning path); it now tolerates falsy input
- `dropped_critical` was not incremented when a non-critical write evicted a critical record from the middle of the ring buffer (and was miscounted in the reverse case)

### Refactored
- `bumpNormal.json` / `colorCorrection.json`: connection fields unified to `input`/`output` (replacing `source_connection`/`target_connection`); vray `input_type`/`input_type_value` unified to `is_normal`/`is_normal_value` and `node_type: ""` removed; dead `input`/`output` keys without consumers removed from the `common` section of `bumpNormal.json`
- Removed unconsumed field: `material.target_connection` in `config/material/*.json`
- `config/builder_naming.json`: fixed disp prefix casing (`disP_` → `disp_`)
- Synced: `config_loader.py` (NodeMapping/ColorCorrectionConfig fields), `bump.py` (removed input_type dual branch), `material_builder.py`, `config_validator.py`, `node_utils.py`, `cc.py`, `test_config_loader.py`
- Docs: `AGENTS.md` gained the unified `bumpNormal.json` schema and the renderer tex-node extension-point notes

### Fixed
- Builder banner log no longer shows a misleading `Unknown`: `qt_maya_logger` now takes a required `label` argument; call sites annotate the action name (Builder / P2D File)
- Quick select sets are now named after the uniquified material node (`QS_` + node name): no longer relies on Maya auto-renaming, the log matches the scene, and set names are deterministic across repeated builds of the same material name

## 2026-08-23

### Added
- Unified structured logger (`core/logger.py`): ERROR/WARN/SKIP/INFO/DEBUG/OK levels, bounded ring buffer, `scope()` context, `poll()` batch consumption; no callback API
- Unified Log tab (`ui/tabs/log_tab.py` + embedded `ui/log_panel.py` LogViewer) shared by all tabs: level/source/text filters, presets, search, copy, clear, auto-scroll, drop counters

### Changed
- Converter / Builder / Batch Builder / Node Tools / Debug validation now write all operational logs into the global panel
- Debug and global log viewer merged into one Log tab; Config Validation controls sit above the shared log table
- Removed all silent `except: pass`, direct `print()` and direct `cmds.warning()` calls from `core/` and `ui/`
- Batch conversion/building progress updates are throttled instead of calling `processEvents()` for every log line
- `Logger` and UI `LogModel` now share `DEFAULT_MAX_RECORDS` (20,000) and both enforce bounded retention

### Fixed
- `Logger.scope(source=...)` now applies source with lexical inheritance semantics: inner scope overrides, empty inner scope inherits, explicit per-call source wins
- `LogModel` no longer grows without bound during long Maya sessions; oldest rows are removed with proper Qt model signals
- Added regression tests for logger overflow, cursor behavior across eviction, concurrent writers, writer+poller, production-scale rollover, and bounded Qt `LogModel`
- `NodeToolsTab` Auto Match Selected no longer probes `node.outColor` on non-shader nodes; it uses cached shader node types, skips `place2dTexture`/`file` leaves, deduplicates BFS destinations, and enforces a per-trace node budget
- Tests added for logger and texture scanner; added `scripts/check_no_silent_pass.py` guard

## 2026-08-22

### Fixed
- Auto Match Selected (`ui/tabs/node_tools_tab.py`): ambiguous nodes are now selected with `replace=True` instead of `add=True` — previously the `add` flag appended nodes already present in the current selection, so the selection never visibly changed and users could not identify the nodes flagged for manual review

## 2026-08-20

### Added
- New **Debug** tab (`ui/tabs/debug_tab.py` + `core/config_validator.py`): validates all JSON config spelling against actual Maya node types (materials / `bumpNormal.json` / `colorCorrection.json`); creates temporary nodes to verify `node_type` and every mapped attribute (incl. prerequisites and displacement blocks), then cleans up
- Validation log is filterable by category (Errors / Warnings / Skipped / OK / Info), defaults to problem-only, entries sorted by priority and color-coded

### Changed
- `core/config_loader.py`: add public `get_all_bn_configs()` / `get_all_cc_configs()` getters
- Main window now has 5 tabs: Converter → Material Builder → Batch Builder → Node Tools → Debug
- Main window refactored from `QDialog` to `QMainWindow` so the title bar shows minimize/maximize buttons and the close button works reliably in Maya 2027 (PySide6/Qt6)

### Fixed
- `core/config_validator.py`: plugin detection now uses `pluginInfo(loaded)` + `loadPlugin` (previously `pluginInfo(exists)` returned false for installed-but-not-loaded plugins, wrongly skipping entire installed renderer groups); installed-but-unloaded plugins are now auto-loaded before validation
- `core/config_validator.py`: the `displacementShader` sentinel `node_type` is now created and its attributes validated (previously all skipped); removed the `COMMON_PLACEHOLDERS` false positive — explicitly defined real attributes (e.g. `RedshiftBumpMap.scale`, `aiNormalMap.input`) are no longer mis-skipped as common placeholders
- `ui/styles.py`: main window background rule now targets `QMainWindow` (previously `QDialog`), restoring the dark `#232323` background after the window refactor

### Documentation
- `CONVERSION_SPEC.md` / `CONVERSION_SPEC_zh.md`: trimmed to conversion-only content (removed Material Builder / Batch Builder / Node Tools / Debug / Project Structure sections that overlapped with README); keeps main material attributes, bump/normal, color correction, displacement, node creation, old-node handling, texture connection compatibility, and batch conversion
- `README.md` / `README_zh.md`: added jump links to both `CONVERSION_SPEC` language versions at the top
- `README.md` / `docs/README_zh.md` / `docs/AGENTS.md`: main window description updated to `QMainWindow` + `QTabWidget`; `docs/AGENTS.md` import example for `converter_ui.py` corrected to `from ui import QtWidgets, shiboken`

## 2026-08-19

### Added
- New **Batch Builder** tab (`ui/tabs/batch_builder_tab.py`) with directory scanning, filename-driven channel parsing, merged parsed/unparsed table (sortable Status), and `Materials to Build` preview list
- `config/texture_channels.json`: filename keyword → channel rules driven by `common.json` builder keys, including common PBR suffixes (Poly Haven / ambientCG / Quixel / Substance / Unity / Unreal presets)
- `core/texture_scanner.py`: non-recursive directory scanning, longest-alias-first matching, token + underscore-tolerant substring matching
- `core/batch_builder.py`: converts scanner output into `MaterialBuilder` short keys and orchestrates batch builds
- `MaterialBuilder` extended channels: Metallic, Opacity, Emission, Transmission, Reflection, Sheen, SSS, and Glossiness (inverted via `file.invert`); new `use_full_chain` option for simple direct connections
- VRayMtl prerequisites now support color/list values (e.g. `reflectionColor: [1, 1, 1]`) via `core/prerequisites.py`
- `config/builder_naming.json`: shorter suffix abbreviations for new builder channels

### Changed
- Material Builder tab UI restructured into 3 channel groups (Color / Scalar / Geometry), each channel with enable checkbox + texture path input; channels now include all 11 supported common attributes (added Metallic, Opacity, Emission, Transmission, Reflection, Sheen, SSS with independent path)
- SSS channel no longer auto-reuses baseColor texture; requires explicit path input like other channels
- Empty texture path with channel enabled now creates an unassigned file node (previously skipped), consistent with batch builder behavior
- Removed the Builder alias layer: manual Builder, Batch Builder, and `MaterialBuilder` now use canonical common attributes directly; `builder_aliases` is no longer part of `config/material/common.json`
- `texture_channels.json` now uses `common_attr` for the canonical `common.json` attribute name
- Batch Builder now passes canonical common attributes directly to Material Builder; removed the `COMMON_ATTR_TO_SHORT` conversion table while preserving existing node naming
- Color-correction node type detection is now driven by `config/colorCorrection.json`; adding a configured CC node type no longer requires updating a hardcoded Python type list
- Tab order in main window: Converter → Material Builder → Batch Builder → Node Tools
- Replaced the isolated "Unparsed Files" panel with an in-table `UNPARSED` status and a `Materials to Build` preview list
- Auto Match Selected (`ui/tabs/node_tools_tab.py`): when filename match and channel match both succeed but return different roles, the file node is treated as ambiguous — skipped (color space unchanged), kept selected, and the conflict is printed to Script Editor for manual review
- Filename color-space keywords now come from `config/texture_channels.json` as the **single source** (grouped by channel `type`: color → srgb, others → raw; aliases < 5 chars filtered); `filenameKeywords` removed from `config/colorSpace.json`
- Channel-match keywords unified: `commonAttributeRoles` in `config/colorSpace.json` is now the single source, aligned with `common.json` canonical names (`metallic`, `normal_bump`, `transmissionColor`, `displacementTexture`); removed `colorSpaces.{role}.attributeKeywords` and the `_norm_attr_keywords` fallback in `node_tools_tab.py` — fixes renderer-specific attributes that were never matched (`bump_input`, `baseMetalness`, `texMap`, `refr_color` etc.), transmission chains now correctly resolve to `srgb`

### Documentation
- `README.md` / `README_zh.md`: add missing files to project structure (`docs/AGENTS.md`, `CHANGELOG_zh.md`, `copy_launch.bat`, `LICENSE`)
- `CONVERSION_SPEC.md` / `CONVERSION_SPEC_zh.md`: fix VRayMtl subsurface mapping (`subsurfaceWeight` → `translucencyAmount`, `subsurfaceColor` → `translucencyColor` instead of `-`); remove non-existent `reflectionColorAmount` prerequisite; fix Builder description from "Converter panel's second tab" to "dedicated second tab"; add missing `copy_launch.bat` and `LICENSE` to project structure
- `AGENTS.md`: add missing `"vray": "vray"` to `renderer_map` example

### Fixed
- `core/converters/attribute.py`: rewrite `_fix_alpha_luminance` — scan by the target config's **actual attribute names** (previously queried logical `common_attr` names, silently failing for renderer-specific names like `metalness`/`opacityMap`/`reflectionGlossiness`), **recursively trace upstream** through intermediate nodes (CC/ramp/layeredTexture/bump) to find `outAlpha`, exempt the `opacity` channel, and keep Redshift skipped — fixes `alphaIsLuminance` never being enabled for float channels (roughness/metallic/bump) after `smart_connect` falls back to `outAlpha`
- `core/material_builder.py`: set `alphaIsLuminance` in `make_tex` after `fileTextureName` so the state is not reset when the file loads

### Refactoring
- `core/material_builder.py`: remove `_new` method-name residue — `_build_color_chain_new` / `_build_rough_chain_new` / `_build_bump_normal_new` / `_build_displacement_new` renamed without the suffix
- Merge the four identical color-channel builders (`_build_emission_chain` / `_build_transmission_chain` / `_build_sheen_chain` / `_build_reflection_chain`) and the baseColor/SSS branches into a parameterized `_build_color_chain(common_attr, name_key, ...)`; scalar channels (roughness/metallic/opacity) unified into `_build_scalar_chain(...)` driven by `use_full_chain` + `invert`
- Remove the dead `use_sss` parameter from `MaterialBuilder.build()` (subsurface construction is gated by `input_paths`, not this flag); update `core/batch_builder.py` and `ui/tabs/builder_tab.py` callers and drop the two `use_sss` assertions in `tests/test_batch_builder.py`
- `core/config_loader.py`: rename `NodeMapping.isNormal` / `isNormal_value` to PEP8 `is_normal` / `is_normal_value` (JSON keys in `config/bumpNormal.json` aligned); remove the dead `has_attr` method

## 2026-08-17

### Removed
- `ui/tabs/transform_tab.py`, `attr_modifier_tab.py`, `locator_tab.py` (and their tabs): Remove Transform Tools / Attr Modifier / Locator panels

### Refactoring
- **Unified Builder config into Convert pipeline**: delete `config/builder_specs.json`; Builder now reads renderer specs from `config/material/*.json` (`node_type`/`plugin`/attribute maps) + `bumpNormal.json` + `colorCorrection.json` + material JSON `displacement` blocks
- New `core/material_builder.py`: build logic moved from `ui/tabs/builder_tab.py` into core, fully config-driven
- `ui/tabs/builder_tab.py`: material type dropdown driven by all material JSONs (new materials appear automatically); full-width BUILD button; optional "Add To Quick Select Set" toggle
- `config/material/*.json`: add `plugin` field; displacement block extended with `file_source`/`lyr_src`/`output`; `VRayMtl` subsurface fixed (`ssColor` → `translucencyColor`, this version has no `ssColor` attribute)
- `config/bumpNormal.json`: add `file_source`/`default_scale` for Builder
- **Migrated pymel to `maya.cmds`** across `core/node_utils.py`, `core/prerequisites.py`, `core/converter.py`, `core/converters/*` (attribute/bump/cc/displacement), `ui/tabs/converter_tab.py` — pymel is no longer supported from Maya 2027; plugs are now plain `"node.attr"` strings

### Bug Fixes
- `core/converters/attribute.py`: float value → `float3` target attribute now broadcasts to `(v, v, v)` (e.g., Arnold `opacity`, V-Ray `opacityMap`, Redshift `ms_radius`)
- `core/node_utils.py`: unwrap `cmds.getAttr()` nested list format `[(1,1,1)] → (1,1,1)`, restoring color value transfer and black-color auto-zeroing (pymel migration regression)
- `config/material/VRayMtl.json`: fix `coatIor` → `coatIOR` (attribute name case error, coat IOR was never transferred)
- `core/converters/cc.py`: preserve source material CC chain during cross-renderer conversion — when the intermediate node (layeredTexture) is shared, the source attribute is reconnected to the original CC instead of being polluted with the target-renderer CC
- Hue mapping: `config/colorCorrection.json` adds `hue_center` per renderer; `core/node_utils.py` converts hue to a universal offset angle [-180, 180] (`0` = no change) — fixes Redshift `hue=0` mapping to Arnold `hueShift=-1` instead of `0`

### Enhancements
- Auto color space matching (`ui/tabs/node_tools_tab.py`, `core/config_loader.py`): channel matching now BFS-traces **all** downstream connections (single-channel `outColorR/G/B`, `outAlpha`, intermediate nodes like colorCorrect/layeredTexture/multiplyDivide/bump) instead of only `outColor`; attribute names are normalized (lowercase, `_`/`-` removed) before matching; Maya default render-list containers are skipped during tracing

### Documentation
- `README.md` / `README_zh.md` / `CONVERSION_SPEC.md` / `CONVERSION_SPEC_zh.md` / `AGENTS.md`: remove removed panels, update Builder config source, pymel → cmds, project structure

## 2026-08-13

### Enhancements
- `copy_launch.bat` (new): Double-click to copy Maya launch command to clipboard, eliminating manual path configuration
- `README.md` / `README_zh.md` / `AGENTS.md`: Add "Option 3: Use bat file" installation method

## 2026-07-14

### Enhancements
- `config/colorSpace.json`: Add `commonAttributeRoles` section defining generic attribute-to-color-space-role mapping
- `core/config_loader.py`: Add `get_expanded_attribute_keywords()` method for dynamic attribute mapping
- `ui/tabs/node_tools_tab.py`: `_match_by_channel()` uses expanded mapping covering all renderer-specific attributes
- Auto match color space now supports all material types without manual maintenance

## 2026-07-05

### Bug Fixes
- Fix Redshift CC node type name error in `node_utils.py` `is_cc_node()` (`rsColorCorrection` → `RedshiftColorCorrection`), causing Redshift color correction chain detection failure
- Fix missing V-Ray mapping in `cc.py` `renderer_map` (added `"vray": "vray"`), consistent with `bump.py` and `displacement.py`

### Code Cleanup
- Extract `renderer_short` mapping as shared constant `RENDERER_SHORT` in `node_utils.py`, eliminating duplicate definitions in `bump.py`, `cc.py`, and `displacement.py`
- Extract `_load_renderer_config` method in `config_loader.py`, eliminating duplicate logic in `_load_bump_normal` and `_load_color_correction`
- Extract `p2d_attrs` list as `BuilderTab.P2D_ATTRS` class constant in `builder_tab.py`, eliminating duplicate definition
- Reuse existing `self.config` instance in `node_tools_tab.py` instead of creating redundant `ConfigLoader()` instances

### Documentation
- `CONVERSION_SPEC.md` / `CONVERSION_SPEC_zh.md`: Add missing `RedshiftStandardMaterial` column to mapping table
- `CONVERSION_SPEC.md` / `CONVERSION_SPEC_zh.md`: Add missing `RedshiftStandardMaterial.json` and `colorSpace.json` to project structure
- `CONVERSION_SPEC.md` / `CONVERSION_SPEC_zh.md`: Fix project structure tree formatting

## 2026-07-02

### Documentation
- `README.md` / `README_zh.md`: Clarify Maya 2024+ support, add PyMEL dependency notes with official documentation links

## 2026-07-01

### Bug Fixes
- Fix `CONVERSION_SPEC.md` mapping table VRayMtl `specularWeight` typo (`reflectionColorAmoun` → `reflectionColorAmount`)
- Remove circular import `show` function at end of `ui/__init__.py`, eliminating circular import risk
- Remove redundant `sys.path` operation in `converter_tab.py` (already handled by `main.py`)
- Fix float3 value to float attribute type incompatibility (e.g., V-Ray opacityMap → Arnold geometryOpacity)
- Fix `attribute.py` missing `import pymel.core as pm` causing conversion to hang
- Fix `_fix_alpha_luminance` detection logic: scan target material actual connections, resolving alphaIsLuminance not enabled after `smart_connect` switches outColor to outAlpha

### Architecture Refactoring
- `core/node_utils.py`: Convert from static method class (`NodeUtils`) to module-level functions, using `import core.node_utils as node_utils`
- `core/converter.py`: Accept optional `logger` parameter, use `node_utils` module internally
- `core/builder_context.py`: Change PySide import to `from ui import QtWidgets`, remove independent try/except
- `core/__init__.py`: Remove silent try/except wrapper, use direct imports
- `ui/tabs/converter_tab.py`: Eliminate duplicate `ConfigLoader`/`NodeUtils` instances, reuse `node_utils` module

### Code Cleanup
- `core/logger.py` (new): Unified logging module with callback support, UI layer registers callbacks to update log panel
- `ui/tabs/node_tools_tab.py`: Bump node types and CC node types now read from config instead of hardcoded
- `core/config_loader.py`: Add `get_all_cc_types()` method
- `core/converters/bump.py`, `displacement.py`: Add `pm.warning()` logging to critical exception paths
- `core/node_utils.py`: Add logging to `set_cc_params`, `transfer_connection_to_plug`, `connect_plug_to_plug`, `delete_node_safe` exceptions
- `core/converters/cc.py`: Add logging to CC connection failures
- `core/converter.py`: Add logging to SG connection failures
- `core/converters/attribute.py`: Add logging to value setting failures and emission weight setting failures
- `core/prerequisites.py`: Add logging to prerequisite attribute setting failures

### UI/UX Improvements
- `ui/tabs/converter_tab.py`: Add `QProgressBar` to batch conversion, call `processEvents()` during conversion to keep UI responsive
- `ui/tabs/builder_tab.py`: Renderer buttons dynamically generated from `builder_specs.json`, adding new renderers only requires config changes
- `core/converter.py`: Wrap `convert_all()` with `cmds.undoInfo(openChunk/closeChunk)`, entire batch conversion can be undone in one step
- `ui/tabs/node_tools_tab.py`: Add "Auto Match Selected" feature, auto-match file node color space based on filename (priority) and connection channel (secondary)
- `config/colorSpace.json`: Refactor to colorSpaces.{role}.{aliases/filenameKeywords/attributeKeywords} structure, support multiple OCIO configurations

### Documentation
- `README.md`: Update feature descriptions and project structure
- `AGENTS.md`: Update architecture notes (NodeUtils changed to module, new logger module)
- `CONVERSION_SPEC.md`: Update project structure, fix mapping table typo
