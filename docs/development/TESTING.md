# Testing

**English** | [简体中文](TESTING_zh.md)

[Home](../../README.md)

Related documentation:

- Architecture: [English](ARCHITECTURE.md) · [简体中文](ARCHITECTURE_zh.md)
- Configuration reference: [English](../reference/CONFIGURATION.md) · [简体中文](../reference/CONFIGURATION_zh.md)
- Conversion reference: [English](../reference/CONVERSION.md) · [简体中文](../reference/CONVERSION_zh.md)
- Color correction reference: [English](../reference/COLOR_CORRECTION.md) · [简体中文](../reference/COLOR_CORRECTION_zh.md)
- Material verification: [English](../verification/MATERIALS.md) · [简体中文](../verification/MATERIALS_zh.md)
- Color correction verification: [English](../verification/COLOR_CORRECTION.md) · [简体中文](../verification/COLOR_CORRECTION_zh.md)

All commands in this document apply to a source checkout. `scripts/`, `tests/`, `.github/` and local verification assets are not included in the user release package.

## Two independent test suites

- **Pure Python suite** (`tests/*.py`): requires no Maya. `tests/conftest.py` stubs `maya.cmds` with a dummy module so modules import under a regular Python interpreter. Qt tests use PySide6 with an offscreen platform. This suite runs in CI.
- **mayapy integration suite** (`tests/mayapy/*.py`): drives the live Maya kernel with real node creation, connections, shading-engine wiring and renderer plugins. Run it locally with Maya's `mayapy` executable. It is not part of CI.

`pytest.ini` sets `addopts = --ignore=tests/mayapy`, so collection and discovery layout stay separate. `tests/support.py` initializes `maya.standalone`, attempts to load the renderer plugins found on the machine (`mtoa`, `redshift4maya`, `vrayformaya`, `lookdevKit`, `RenderMan_for_Maya`), filters unavailable renderers generically, and starts each test case with a fresh empty scene.

The mayapy suite prints one environment line at startup:

```
[mayapy] maya=... python=... ocio=... plugins[...]
```

Read that line before trusting a green run. A run with many skips may not have exercised renderers whose plugins are missing. The cross-material conversion matrix and renderer-specific integration tests broaden automatically when a plugin is installed.

PySide2 and Maya 2024 behavior and Windows path behavior are covered only by the local mayapy suite; CI runs on Linux with Python 3.11 and PySide6.

## Running tests

### Pure Python suite

Basic run:

```
python -m pytest tests/ -v
```

CI-equivalent run with the offscreen Qt platform and per-test timeout:

```
python -m pytest tests/ -v --timeout=120
```

On Linux/macOS shells set `QT_QPA_PLATFORM=offscreen` before the command. On PowerShell set it first:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest tests/ -v --timeout=120
```

Development-only dependencies come from `requirements-dev.txt` (`pytest`, `pytest-timeout`, `PySide6`); the shipped tool itself has zero external runtime dependencies.

### mayapy integration suite

```
mayapy -m unittest discover -s tests/mayapy -t tests -v
```

- `-t tests` places `tests/` (home of `support.py`) on `sys.path`; `tests/mayapy/__init__.py` also inserts it when imported during discovery.
- Plugin availability is queried once at import and reported by `support.describe_environment()`.
- `test_isolated_render_threads_live.py` does not launch a real render process: it tests the thread-limit helpers, parsers, copy safety and scene preparation with fakes or throwaway scenes and a mocked subprocess.

### Launcher smoke test

Run from the repository root in a fresh process so existing tools and windows are not touched:

```
mayapy tests/launcher_smoke.py
```

It exercises the real launcher with Maya's Qt binding and simulated foreign modules, checks six launch orders, window replacement, unchanged `sys.path` and busy-window reload refusal. The pure suite covers the same launcher behavior with PySide6 and stubbed Maya commands in `test_main_entry.py`.

### Guard scripts

```
python scripts/check_no_silent_pass.py
```

`check_no_silent_pass.py` is an AST structural check over `material_convert/core/` and `material_convert/ui/`: every `except` handler must log, re-raise, call `report_terminal`/`_report_terminal`, or carry an explicit `# noqa: silent-fallback <reason>` marker (only for cases where even stderr is unavailable); direct `print()` and `cmds.warning()` calls are rejected.

## CI workflow

`.github/workflows/test.yml` runs on pushes to `main` and pull requests on `ubuntu-latest` with Python 3.11 and PySide6:

1. install Qt system libraries and `requirements-dev.txt`;
2. run `python -m pytest tests/ -v --timeout=120` with `QT_QPA_PLATFORM=offscreen`;
3. run `python scripts/check_no_silent_pass.py`;
4. run `python scripts/build_release.py --validate-only`.

CI has no multi-platform matrix, does not run the mayapy suite, and does not package or upload release artifacts. `.github/workflows/release.yml` is the separate manual/tag release workflow described below. `tests/test_release_build.py` covers its whitelist, checksum, release notes and workflow assertions offline.

## Test coverage

### Pure Python suite (`tests/*.py`, CI)

| Area | Files | Coverage highlights |
|---|---|---|
| Config, schema, architecture | `test_config_schema.py`, `test_config_loader.py`, `test_config_validator.py`, `test_core_architecture.py` | Offline JSON structure and cross-reference validation, loader atomicity and registry policies, runtime validator with fake Maya commands, AST dependency/import guards, removed legacy flat modules, and a clean subprocess proving offline imports and root `config/` resolution |
| Conversion and result models | `test_converter.py`, `test_attribute_converter.py`, `test_emission_scale.py`, `test_bump_converter.py`, `test_bump_legacy.py`, `test_displacement_converter.py`, `test_conversion_results.py`, `test_sg_slot_transactions.py`, `test_builder_integration.py`, `test_metallic.py`, `test_texture_stats.py` | Attribute transfer and inversion, black zeroing, `emission_scale` configuration/read/ratio/combinations/loss warnings and snapshot lifecycle, bump/normal space preservation, legacy embedded-path normals, displacement failure propagation, result classification, shading-engine slot transactions/rollback/conflicts, builder integration, config-driven metallic approximation and PNG statistics |
| Color correction | `test_cc_parameters.py`, `test_cc_mapping.py`, `test_cc_conversion.py`, `test_cc_topology.py`, `test_cc_output_roles.py`, `test_cc_renderman.py` | Pure parameter contract, encode/decode and source/target planning, mode application and failure handling, in-place topology and recovery, config-driven output roles, renderer-specific CC config integration/guards |
| Builder and texture | `test_builder_context.py`, `test_material_builder.py`, `test_batch_builder.py`, `test_batch_builder_editing.py`, `test_batch_builder_tab.py`, `test_texture_candidates.py`, `test_texture_scanner.py`, `test_filename_match.py` | Naming/connections, builder chains and issues, batch build orchestration, editable scan model and offscreen Qt table actions, candidates/grouping/build plans, scanner parsing and shared filename matching |
| Colorspace | `test_colorspace.py`, `test_colorspace_tab.py` | Name/channel drivers, role resolution, match states, evidence completeness, apply/revalidation, offscreen Colorspace tab behavior |
| Node tools, logging, UI and startup | `test_node_utils.py`, `test_prerequisites.py`, `test_logger.py`, `test_log_model.py`, `test_feedback.py`, `test_busy_guard.py`, `test_main_entry.py` | Node helpers on stubs, prerequisite dictionaries, bounded logger and UI mirrored model, best-effort feedback, re-entrancy guard, real launcher isolation |
| Operation reports and history logs | `test_operation_report.py`, `test_operation_report_ui.py` | Logger optional events/details and independent sinks, nested/retry session boundaries, filename conflicts/unsaved and same-name scenes/directory delete-recreate, incremental writes/flush policy (non-DEBUG immediate, DEBUG 0.25 s throttle, no background timer) and finalization-failure partial preservation, single warning on write failure with memory fallback, export text redaction, Markdown table/node/fence escaping, mixed/all-success/all-failed/rollback-failure/floating reports, complete capture beyond 20,000 records, Copy Report / Copy Full Report menus and button state, clipboard retry, cross-scene/clear-live-log snapshot isolation, file deletion/write-failure fallback, display filter independence, Open Log Folder and Clear Log preserving disk history, no files on window open/tab switch |
| Installer and release | `test_installer.py`, `test_release_build.py` | Drag-and-drop installer dialog, Shelf marker/update/save, partial-update rollback, copy/in-place modes and backups, copy-update preservation of `logs/` history, release exclusion of logs and `.gitignore`, strict-whitelist ZIP and SHA256 sidecar, release notes, workflow assertions |

`test_core_architecture.py` encodes the domain dependency rules from [ARCHITECTURE.md](ARCHITECTURE.md) ([简体中文](ARCHITECTURE_zh.md)) and verifies no core file imports UI or uses absolute/top-level internal imports.

### mayapy integration suite (`tests/mayapy/*.py`, local)

| Area | Files | Coverage highlights |
|---|---|---|
| Config, nodes and prerequisites | `test_config_validator_live.py`, `test_node_utils_live.py`, `test_prerequisites_live.py`, `test_node_tools_live.py`, `test_builder_context_live.py` | Real node/attribute validation and cleanup, node identification/creation/selection, material and attribute prerequisites, Node Tools logic, builder naming/connections/layered nodes |
| Conversion, CC and round-trip | `test_conversion_matrix_live.py`, `test_conversion_texture_live.py`, `test_conversion_complex_live.py`, `test_conversion_bump_normal_live.py`, `test_conversion_special_live.py`, `test_conversion_alpha_luminance_live.py`, `test_conversion_displacement_live.py`, `test_converter_flow_live.py`, `test_failure_reporting_live.py`, `test_cc_conversion_live.py`, `test_scene_roundtrip_live.py`, `test_pxrsurface_renderman_live.py`, `test_emission_conversion_live.py`, `test_emission_roundtrip_live.py` | Available-renderer conversion matrix, texture-driven networks, complex builder-built networks, bump/normal and normal space, glossiness inversion/black zero/emission/same-renderer reuse, alphaIsLuminance, displacement, SG transaction/failure flow, batch isolation/undo/progress, critical vs issue reporting, live CC conversion (connected/constant inputs, alpha output, mode/parameter readback, derived/guarded paths, failure injection, in-place chains, shared consumers, reuse/rollback), build-save-reopen-convert round-trip and renderer integration (including RenderMan/PxrSurface); `emission_conversion_live` covers OpenPBR divisors/unit switches/read failures/zero/HDR/textures/animation/shared CC/undo and PxrSurface→VRay losses, while `emission_roundtrip_live` records creation (including nodes created temporarily then deleted) and scene differences over five-round round trips |
| Builder and workflows | `test_material_builder_live.py`, `test_batch_builder_live.py`, `test_material_workflows_live.py` | Every supported channel and chain mode for loaded renderers, prerequisites, batch build order/progress/undo, editable texture selections/assignments/build plan and single-step undo |
| Colorspace | `test_colorspace_live.py` | Filename and channel drivers, preview/apply with the machine's OCIO config, ignore rules |
| Isolated render thread tooling | `test_isolated_render_threads_live.py` | Limit validation, command/env contracts, hook idempotence and command rewriting, evidence parsers, source-preserving scene preparation and preflight rejection; no real render is launched |
| Performance baseline | `test_perf_baseline.py` | Fixed-scenario `cmds` call counts and elapsed times printed as `[perf]` lines; a comparison baseline, not a hard pass/fail benchmark |

## Live-scene verification (local, not CI)

Live-scene verification is a local, non-CI activity against a read-only client scene:

- Never record scene paths, file/node names, local usernames, machine paths or rendered assets in the repository, formal docs or committed files.
- Verification scripts and intermediate outputs belong in Git-ignored temporary working directories, not in deliverables.
- The original scene and its references are never saved or modified. Every report, log, EXR or PNG preview is written into a newly created unique temporary directory.
- One-off diagnostic scripts take explicit `--scene` and `--out-dir` arguments; verify steps also need `--repo` or the repository working directory, and saving a temporary render scene requires an explicit `--camera`.
- Synthetic reference scripts are kept locally outside formal docs. The Arnold synthetic-reference setup disconnects the default `defaultArnoldRenderOptions.imagers` connection and requires a new empty output directory.

Condition, method, results and applicability of the color-correction verification are recorded in [COLOR_CORRECTION.md](../verification/COLOR_CORRECTION.md) ([简体中文](../verification/COLOR_CORRECTION_zh.md)); material conversion reports are in [MATERIALS.md](../verification/MATERIALS.md) ([简体中文](../verification/MATERIALS_zh.md)).

## Isolated rendering CPU-thread limit (hard constraint)

This rule applies to every render, including probes, calibration, previews, batch renders and acceptance renders, from a main agent or any subagent.

- **The total CPU rendering threads across all concurrent work on the same machine must never exceed 20.** For a single task set the limit to 20. When multiple tasks run concurrently, the main agent assigns each task a positive integer budget and the sum of all active allocations must not exceed 20. Automatic/all-core settings are forbidden.
- Set the limit only through this process, a child-process environment, or an isolated scene copy. Never modify user preferences or the original scene.
- Check the thread budget and setting before launching; after every actual render, verify the actual thread count from the renderer's required evidence. If the limit cannot be confirmed, evidence is missing, or any observed count exceeds the assigned budget: stop launching new renders and report the problem to the user.
- Readback of scene attributes, hook installation and visible command arguments are preflight checks only. They never replace actual render evidence.

| Renderer | Limit mechanism | Required actual-render evidence |
|---|---|---|
| V-Ray (Maya 2024) | CLI: `Render.exe -r vray -threads <N> "isolated_scene.ma"`, with `-threads <N>` after `-r vray` and before the scene path. On the isolated scene copy set `vraySettings.sys_max_threads = <N>`; `0` means automatic and is forbidden. The CLI removes render-layer overrides for this attribute, so use it only on an isolated copy. The scene-attribute method has been render-verified; the CLI option has been checked against the renderer description XML. | Output EXR metadata field `vrayInfo/threads`, read from every rendered frame with `oiiotool.exe --info -v "frame.exr"` and matched by `Select-String 'vrayInfo/threads'`; the value must equal the assigned budget (`N <= 20`). |
| Arnold (Maya 2024) | CLI: `Render.exe -r arnold -ai:threads <N> "isolated_scene.ma"` (option definition from the renderer description XML). On the isolated scene copy set `defaultArnoldRenderOptions.threads_autodetect = 0`, then `defaultArnoldRenderOptions.threads = <N>`. Using CLI and scene attributes together was verified in 22 EXRs to record `arnold/threads=20`. | Output EXR metadata field `arnold/threads`, checked for every rendered frame with `oiiotool.exe --info -v "frame.exr"` and `Select-String 'arnold/threads'`; every value must be within the assigned budget. |
| Redshift (2027.1.0) | Set `env["REDSHIFT_CPUAFFINITY"] = "<N>"` in the environment passed to the render subprocess, never in user preferences or the original scene. | Render log line `Various systems will use up to <N> threads`; every occurrence must be within the budget. 24 CUDA renders confirmed this CPU helper-thread limit. The pure CPU backend is unverified, so this rule cannot be claimed as verified for pure CPU rendering. |
| RenderMan for Maya (Maya 2027, `Render.exe` batch) | The batch path does not forward the `rfmRenderThreads` preference. In the isolated scene copy, write the self-contained Python hook MEL into every existing `defaultRenderGlobals.preRenderMel` and `preMel` attribute and read each back; if neither attribute exists or any readback differs, stop. The hook wraps `rfm2.render.rman_cmd` once inside the isolated render process and appends `-numThreads <N>` to `render` commands. Existing `-numThreads`/`-t` values must match; matching flags are not duplicated and conflicting or unparseable flags stop. Repeated installation with the same limit is idempotent; a different limit stops instead of nesting wrappers. Resolve `etc/rendermanRenderer.xml` from `RMANTREE`/`RFMTREE`/`MAYA_PLUG_IN_PATH`/`MAYA_RENDER_DESC_PATH` or plugin paths and add its directory to the child's `MAYA_RENDER_DESC_PATH`; refuse to launch when no description is found. | Render log must contain at least one line matching `Rendering with ... N render threads`, and **all** observed `N` values must be within the assigned budget. Hook-installed and command-marker values must also be within budget. A missing line or an over-limit value fails the run; MEL readback, hook confirmation or command arguments alone are insufficient proof. |

### Thread-limit tool and commands

`scripts/isolated_render_threads.py` is standalone (standard library plus Maya modules only when preparing/launching). It never imports another project, never modifies `sys.path`, and contains no hardcoded machine-specific install path. It supports `mel`, `prepare`, `verify`, `check-exr` and `run`:

```
mayapy scripts/isolated_render_threads.py prepare --source-scene <source.ma> --work-dir <new-work-dir> --limit 20 --renderer <renderer> --report <report.json>
python scripts/isolated_render_threads.py verify --renderer <renderman|redshift> --limit 20 --file <render.log>
python scripts/isolated_render_threads.py check-exr --renderer <arnold|vray> --limit 20 --exr <frame.exr>
python scripts/isolated_render_threads.py mel --limit 20
python scripts/isolated_render_threads.py run --report <report.json> --render-exe <Render.exe> --log <render.log> --exr <frame.exr>
```

- `prepare` (runs under `mayapy`): copies the source scene byte-for-byte into a new run directory, verifies SHA-256 before/after, opens only the copy with script nodes disabled, applies readback settings or the pre-render hook only to the copy, saves `<stem>_isolated.ma`, and writes a JSON report containing the source/copy/isolated hashes, limit, renderer, readback, hook data and expected evidence kind. It refuses an existing run directory and fails if the source changes.
- `run` re-validates the prepared report schema/status/limit, source and isolated hashes, readback/preflight data, resolves RenderMan's description path before spawn, builds the `Render.exe` command with the limit argument before the scene, writes a log, and monitors it. During log monitoring, an observed log thread count above the limit kills the process tree; Arnold and V-Ray thread counts are checked from output EXR metadata after the process. A failed spawn, timeout, non-zero exit, changed source, or missing/over-limit actual evidence makes the run fail.
- `verify` validates RenderMan/Redshift logs; `check-exr` validates Arnold/V-Ray EXR metadata via `oiiotool`; `--oiiotool` selects the tool executable. For Arnold/V-Ray, `run` requires `--exr` so rendered metadata can be checked.
- The live tests for this script use fake processes or scene preparation only and never launch `Render.exe`; the script is intentionally outside CI.

## Release package and installer verification

Build and verify the strict-whitelist release package locally (requires no rendering):

```
python scripts/build_release.py --validate-only
python scripts/build_release.py --output dist
python scripts/verify_release_package.py --archive dist/materialConvert_v1.1.2.zip
```

`build_release.py --validate-only` audits without writing files:

- whitelist membership: required root files (`install.py`, `main.py`, `VERSION`, `README.md`, `LICENSE`), icons, `material_convert/**/*.py`, `config/**/*.json`, `docs/**/*.md` and document images; rejects symlinks/reparse points, cache files/directories, nested archives, credential names, duplicate case-insensitive names and unsafe member paths;
- UTF-8 text, JSON syntax and duplicate keys, PNG CRC/chunks/dimensions, WebP chunks and metadata limits;
- sensitive scan for personal/local machine markers, absolute paths, UNC/file URIs, temporary/user-directory references, private keys and credentials, including PNG text metadata;
- bilingual pairing of every docs Markdown pair, local Markdown links and anchors remaining inside the package, no absolute/backslash links;
- `VERSION` matching `material_convert.__version__`, and a non-empty `CHANGELOG.md` section for the version.

`build_release.py --output dist` repeats validation, builds a deterministic ZIP with one top-level `materialConvert/` folder, verifies ZIP membership/CRC/content, writes the `.sha256` sidecar, and refuses to overwrite existing outputs unless `--force` is passed. `--tag <vX.Y.Z>` checks the tag against `VERSION`; `--release-notes [--notes-output <file>]` extracts the changelog section for the version.

`verify_release_package.py` uses only synthetic temporary directories and throwaway `MAYA_APP_DIR` profiles; it never touches the user profile, scenes, renderer plugins or a render. It extracts the archive into a path with spaces and non-ASCII characters, starts a mayapy child process, loads `main.py` checking `sys.path` stays unchanged and every `material_convert` module and config directory resolves from the extracted source, performs a copy installation transaction with an in-memory Shelf adapter, checks installed files and absence of caches, deletes the extracted source, then starts a second fresh-profile process that loads the installed copy and verifies modules/config come from the copy and the source is gone. Pass `--mayapy <mayapy>` or set `MAYAPY`; `--report <file>` writes a JSON report on request.

`.github/workflows/release.yml` runs for manual `workflow_dispatch` and `v*` tags with read-only default permissions. Its build job runs the offline tests, silent-logging guard, tag/source validation, builds the archive and checksum, extracts release notes and uploads artifacts. A separate publish job runs only for `v*` tags with `contents: write`, downloads the artifacts, verifies `VERSION` equals the tag, verifies the checksum and changelog section, and creates a draft GitHub release. `test_release_build.py` asserts the packaging and workflow rules offline.

## Manual UI checklist (not automatable in CI)

Run these in Maya after changes touching UI or scene wiring:

1. Two-SG material with an injected surface and displacement connection failure: touched SG wiring is restored, the result reports failure, and one undo reverts the batch.
2. Shared non-default layeredTexture/CC chain across renderers: save first; replacement redirects every downstream plug (source and unselected shared consumers), disconnects old links, keeps the old CC and intermediate nodes, and creates no clones or compensation nodes. A late material failure rolls back only that material's CC rewiring with failures reported; earlier successful materials stay; batch undo restores the whole batch.
3. Object-space normal conversion: target switch is preserved where supported; an unsupported target reports it instead of silently dropping it.
4. Legacy embedded-path normal node: no `place2dTexture`, p2d creation failure, partial UV failure, retry after failure and an existing same-name file node are handled and reported.
5. Batch Builder directory containing duplicate Roughness and Glossiness channels: conflict rows are visible and Skip Materials With Conflicts omits them; edits/undo work and a rescan discards edits only after confirmation.
6. During a batch: click again, switch tabs and submit, close the window, and interrupt with an injected exception: no re-entry occurs and buttons/progress recover.
7. Startup scenarios: missing `__file__`, foreign `__file__`, leftover `main` module, another tool already imported `core`/`ui`, and reload while busy — the correct root loads and a busy window is not reloaded.
8. Colorspace: stale suggestions are skipped on revalidation; incomplete channel-only evidence is downgraded to `AMBIGUOUS`; opening Log does not change the Maya selection, and right-click Select Node selects the recorded nodes only.
9. Log tab: hidden-tab polling pauses and catches up on show; evicted rows are removed from the table; Config Validation marks unavailable plugins SKIP rather than ERROR; Clear Log keeps history files and Open Log Folder opens the current scene directory.
10. Converter Copy Report: disabled before and during the first conversion; after completion the main button copies the body matching the file body, Copy Full Report includes complete DEBUG, Open Report/Open Log Folder open the current report file and folder; when the file is deleted or writing failed the body still copies from memory; clipboard failure prompts and allows retry.

## Development workflow

1. After editing code, rerun root `main.py` through the Shelf; if stale module caches persist, close the window and rerun.
2. Run the pure suite (`python -m pytest tests/ -v --timeout=120` with offscreen Qt).
3. Run `python scripts/check_no_silent_pass.py`.
4. Run the local mayapy suite (`mayapy -m unittest discover -s tests/mayapy -t tests -v`) and read the `[mayapy]` environment line.
5. Run `python scripts/build_release.py --validate-only`; build and verify a release archive only when release packaging is being checked.
6. Before delivery ensure `.py` files contain no Chinese characters:
   `git grep -nP '[\x{4e00}-\x{9fff}]' -- '*.py'` must produce no output.
