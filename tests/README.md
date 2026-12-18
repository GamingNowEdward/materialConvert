# Tests

The [KitBash3D Storefronts test report](../docs/TEST_REPORT_KB3D.md) covers a separate
local scene test across 30 conversion directions. The automated suites below
do not require the commercial asset.

The suite is split in two independent halves:

- **Pure Python** (`tests/*.py`) — no Maya required. `tests/conftest.py` stubs
  `maya.cmds` with a dummy module so imports work under any system Python. This
  half runs in CI.
- **mayapy integration** (`tests/mayapy/*.py`) — drives the live Maya kernel
  (real node creation, connections, shading-engine wiring, renderer plugins). Run
  locally with Maya's `mayapy.exe`. **Not** part of CI.

## Layout

```
tests/
  launcher_smoke.py               # isolated real Qt window with simulated foreign modules
  conftest.py                     # stubs maya.cmds for the pure suite
  support.py                      # shared mayapy harness (import-safe)
  test_*.py                       # pure suite (CI)
  mayapy/
    __init__.py                   # puts tests/ on sys.path, prints the environment
    test_config_validator_live.py
    test_node_utils_live.py
    test_conversion_matrix_live.py
    test_perf_baseline.py
    ...
```

`pytest.ini` sets `addopts = --ignore=tests/mayapy`, so a plain `pytest` run only
collects the pure suite. CI runs on **ubuntu-latest** (Python 3.11 + PySide6) with
the dependencies from `requirements-dev.txt`, then runs
`scripts/check_no_silent_pass.py`. That guard is an **AST structural check**: every
`except` handler must log, raise, call `report_terminal`, or carry an explicit
`# noqa: silent-fallback <reason>` marker; `print` / `cmds.warning` are detected
via AST. PySide2 / Maya 2024 and Windows path behaviour are covered by the local
mayapy suite only.

## Pure suite (no Maya)

```
python -m pytest tests/ -v
```

## mayapy suite (Maya required)

```
mayapy -m unittest discover -s tests/mayapy -t tests -v
```

With Maya 2024 on Windows:

```
"C:\Program Files\Autodesk\Maya2024\bin\mayapy.exe" -m unittest discover -s tests/mayapy -t tests -v
```

- `-t tests` puts `tests/` (home of `support.py`) on `sys.path`.
- `tests/support.py` starts `maya.standalone`, loads the renderer plugins found on
  the machine (mtoa / redshift4maya / vrayformaya / lookdevKit) and gives every
  test a fresh scene.
- The run prints one `[mayapy] maya=... python=... ocio=... plugins[...]` line:
  **read it before trusting a green run** — a suite that passed with many skips
  did not exercise the renderers that were not installed.
- Renderer plugins that are not installed are filtered out generically, so the
  conversion matrix only runs for what is available and widens automatically once
  a renderer is installed.
- `test_perf_baseline.py` prints `[perf]` lines (cmds call counts and elapsed
  time) for one fixed scenario; it is a comparison baseline, not a benchmark with
  hard thresholds. PySide2 (Maya 2024) behaviour is only covered here.

## Coverage

### Pure suite (`tests/*.py`, CI)

| Domain | Files |
|---|---|
| Config & architecture | `test_config_schema.py`, `test_config_loader.py`, `test_config_validator.py`, `test_core_architecture.py` |
| CC conversion (decode/encode, mapping, failure handling, topology) | `test_cc_parameters.py`, `test_cc_mapping.py`, `test_cc_conversion.py`, `test_cc_topology.py` |
| Material conversion & result models | `test_converter.py`, `test_attribute_converter.py`, `test_bump_converter.py`, `test_bump_legacy.py`, `test_displacement_converter.py`, `test_conversion_results.py` |
| Builder | `test_builder_context.py`, `test_material_builder.py`, `test_batch_builder.py`, `test_batch_builder_editing.py`, `test_batch_builder_tab.py` |
| Texture & colorspace | `test_texture_candidates.py`, `test_texture_scanner.py`, `test_filename_match.py`, `test_colorspace.py`, `test_colorspace_tab.py` |
| Node tools, logging, UI & startup | `test_node_utils.py`, `test_prerequisites.py`, `test_logger.py`, `test_log_model.py`, `test_feedback.py`, `test_busy_guard.py`, `test_main_entry.py` |

`test_core_architecture.py` guards the domain-based `core/` layout with AST
checks (allowed cross-domain dependencies, relative internal imports, no UI
imports, no legacy forwarding modules) and a clean subprocess check for offline
`models` / `NameDriver` imports plus root JSON config path resolution.

### mayapy integration suite (`tests/mayapy/*.py`, local)

| Domain | File |
|---|---|
| Config validation (real nodes, incl. `invert`) | `test_config_validator_live.py` |
| node_utils (identify / create / CC / collect / selection) | `test_node_utils_live.py` |
| Cross-material conversion matrix (all pairs) | `test_conversion_matrix_live.py` |
| Texture-driven connections | `test_conversion_texture_live.py` |
| Complex Builder-built architectures | `test_conversion_complex_live.py` |
| Bump / normal conversion (incl. normal-space preservation) | `test_conversion_bump_normal_live.py` |
| Special handlers (glossiness invert, black-zero, emission, same-renderer reuse) | `test_conversion_special_live.py` |
| alphaIsLuminance (enable / failed-commit preservation / exempt / cross-network / Redshift skip) | `test_conversion_alpha_luminance_live.py` |
| Displacement (sentinel / real node / failure propagation) | `test_conversion_displacement_live.py` |
| Converter flow (SG rewiring / batch / progress / transactional rollback) | `test_converter_flow_live.py` |
| CC live conversion (connected and constant inputs, input failure abort, outAlpha scalar channel, target mode/parameter readback, guarded Redshift updated scope and derived outputs, failure injection, in-place chains/shared consumers/reuse/rollback) | `test_cc_conversion_live.py` |
| Prerequisites (material / attribute level, failure reporting) | `test_prerequisites_live.py` |
| BuilderContext (naming / connections / layered) | `test_builder_context_live.py` |
| MaterialBuilder (all channels, full/simple chain, ramp, QSS) | `test_material_builder_live.py` |
| BatchBuilder (build / batch / progress) | `test_batch_builder_live.py` |
| Editable texture workflow (candidate choice / assignment / undo, edited build plan, single-step undo) | `test_material_workflows_live.py` |
| Colorspace matcher (filename / channel / apply / ignore) | `test_colorspace_live.py` |
| Node Tools logic (node-type groups / SG rename / P2D→file) | `test_node_tools_live.py` |
| Scene round-trip (build → save → reopen → convert → save → reopen) | `test_scene_roundtrip_live.py` |
| Failure reporting (critical abort / non-critical issues) | `test_failure_reporting_live.py` |
| Performance baseline (`cmds` counts / timings) | `test_perf_baseline.py` |

CC in-place topology is covered by pure-suite `test_cc_topology.py` and the live CC conversion cases above.

## Live-scene verification lab (local, not CI)

The live-scene verification lab used a local read-only live scene (client asset; scene path/file/node names
and rendered assets are not recorded here or committed). The original scene and
references were opened read-only and never saved. All logs/JSON/EXR/PNG outputs
are written into a **new empty temporary directory** supplied with `--out-dir`.

- `opencode/cc_lab/p7_reference_render.py` (local archive, ignored by Git) — builds tiny 64×64
  full-frame flat-plane synthetic reference scenes and renders linear float EXR
  through `Render.exe` for bypass/gain 2/gain 1.25/gain 0.1 cases; records
  numeric/uniformity errors, license/watermark log lines and PNG previews. Only
  the synthetic Arnold reference scenes disconnect MtoA's default
  `defaultArnoldRenderOptions.imagers` connection (the tested minimal
  correction) so the flat reference is not altered by the default imager;
  V-Ray synthetic scenes are unchanged. Requires a new/empty `--out-dir`.
- Scene-only one-off diagnostics are **not** kept in the repo; they are retained
  under `<local_temp_evidence_root>/tools/` outside the repo (untracked):
  - `tools/p7_scene_verify.py` — one fresh Maya 2024 mayapy round per target
    renderer (`arnold`/`aiOpenPBRSurface`, `vray`/`VRayMtl`). Requires explicit
    `--scene` (absolute path), a new/empty `--out-dir`, `--repo <repo_root>`
    (or running from the repo working directory) for `material_convert`
    imports, and `--camera <scene_camera>` when `--save-render-scene` is used.
    Verifies scene/reference hashes, OCIO, source materials/SGs/CCs, target
    CCs/effective gains, SG wiring, V-Ray old 37 out-of-range materials, and
    issue causes. Writes `round_<renderer>.json`, per-material/per-CC/per-SG
    JSON and `conversion_<renderer>.log`; `--save-render-scene` also writes a
    temporary converted scene copy inside the same output directory.
  - `tools/p7_scene_preview.py` — small (320×180) camera preview render of a
    temporary converted scene copy through `Render.exe`; requires explicit
    `--scene`, `--renderer`, `--camera` and a new/empty `--out-dir`; parses
    license logs and records limitations; writes `scene_preview_<renderer>.json`
    / `.exr` / `.png` and a render log.
  - `tools/p7_scene_preview_render.py` — helper preview renderer; requires
    explicit `--scene`, `--renderer`, `--camera` and a new/empty `--out-dir`;
    writes `preview_<renderer>.exr` / `.png` and result JSON.
  Previews only check the render output pipeline; the converted scene has only
  Redshift lights (not converted) and the source scene reports missing external
  textures, and the actual Arnold/V-Ray previews are unusable for
  appearance/lighting/pixel acceptance (Arnold magenta silhouette on black,
  V-Ray near black).

```powershell
$out = Join-Path $env:TEMP ("material_convert_verify_" + (Get-Date -Format 'yyyyMMdd_HHmmss'))
$repo = (Get-Location).Path
$tools = '<retained_temp_root>\tools'
$scene = '<local_scene>.ma'
$camera = '<scene_camera>'
& '<Maya2024>\bin\mayapy.exe' -B "$tools\p7_scene_verify.py" `
  --repo $repo --scene $scene `
  --target-renderer arnold --target-node-type aiOpenPBRSurface `
  --out-dir "$out\arnold" --save-render-scene --camera $camera
& '<Maya2024>\bin\mayapy.exe' -B `
  opencode/cc_lab/p7_reference_render.py --out-dir "$out\reference"
python -B "$tools\p7_scene_preview.py" `
  --scene "$out\arnold\converted_render_arnold.ma" `
  --renderer arnold --camera $camera --out-dir "$out\preview_arnold"
```

The historical local live-scene verification results (run before the new CC mappings; including
the Arnold synthetic-reference retest and unusable preview limitations) are summarized in
[`docs/CONVERSION_SPEC.md#cc-live-verification`](../docs/CONVERSION_SPEC.md#cc-live-verification).
Full color-chart and synthetic-board tables are kept in
[`docs/CONVERSION_SPEC_zh.md#cc-results`](../docs/CONVERSION_SPEC_zh.md#cc-results), with the English summary in
[`docs/CONVERSION_SPEC.md#cc-results`](../docs/CONVERSION_SPEC.md#cc-results). The real project scene, reference assets and rendered images
are never added to the repository.

## Manual UI checklist (not automatable in CI)

Run these in Maya after a change that touches UI or scene wiring:

1. Two-SG material; inject a surface and a displacement connection failure →
   connections are restored, the result says so, and one undo reverts the batch.
2. Shared non-default layeredTexture/CC chain across renderers → save first;
   the replacement redirects every downstream plug (source and unselected
   shared consumers), old links are disconnected, and the old CC plus
   intermediate nodes stay in place with no clones or compensation nodes.
   A late material failure rolls back only that material's CC rewiring with
   failures reported while earlier successful materials stay; batch Undo
   restores the whole batch.
3. Redshift ↔ V-Ray object-space normal → target switch is 2; Arnold target
   reports the unsupported space.
4. Legacy RedshiftNormalMap: no P2D, P2D creation failure, partial UV failure,
   retry after failure, manually created same-name file.
5. Batch Builder directory with `rock_Roughness.png` + `rock_Glossiness.png` →
   CONFLICT rows visible, skip toggle works.
6. During a batch: click again, switch tabs and submit, close the window,
   interrupt with an exception → no re-entry, buttons and progress bar recover.
7. Four startup scenarios (no `__file__`, foreign `__file__`, leftover `main`
   module, another tool already imported `core`/`ui`) → the correct root loads.

Run `mayapy tests/launcher_smoke.py` in a fresh process from the repository root
to exercise the launcher with Maya's Qt binding. It simulates the other tools'
module registrations without running their code. The pure suite runs the same
window checks with PySide6 and stubbed Maya commands.
