# PBR Material Converter

**English** | [简体中文](docs/README_zh.md)

**Installation:** [Installation, upgrade and manual uninstall](docs/INSTALL.md) | [简体中文](docs/INSTALL_zh.md)

**Conversion Specification:** [English](docs/CONVERSION_SPEC.md) | [简体中文](docs/CONVERSION_SPEC_zh.md)

**Renderer JSON Config Guide:** [English](docs/CONFIG_GUIDE.md) | [简体中文](docs/CONFIG_GUIDE_zh.md)

Maya toolkit for PBR material conversion, building, and scene management across Arnold / Redshift / V-Ray.

## Installation and launch

Download `materialConvert_v1.0.0.zip` and its `.sha256` sidecar, verify the archive hash (for example `Get-FileHash .\materialConvert_v1.0.0.zip -Algorithm SHA256` in PowerShell) and extract the archive. The release package has one top-level `materialConvert/` folder containing `install.py`, `main.py`, `material_convert/`, `config/`, `icons/`, `docs/`, `VERSION`, `README.md` and `LICENSE`. In Maya, drag `materialConvert/install.py` into the viewport. See the [installation, upgrade and manual uninstall guide](docs/INSTALL.md) for complete steps and troubleshooting.

- **Installer window:** the English dark-themed window follows `material_convert/ui/styles.py`, displays the package version and both actual installation paths, and preselects no mode. The Install button stays disabled until you choose a mode; nothing is written to files or the Shelf before confirmation, and Cancel or closing the window makes no changes.
- **In-place reference:** no files are copied. The Shelf button launches the sibling `main.py` from the extracted folder. Keep that folder in place; if you move or rename it, drag `install.py` into Maya again to repair the button.
- **Copy installation:** the release files are copied to `materialConvert/` inside Maya's user script folder (`cmds.internalVar(userScriptDir=True)`). The Shelf button launches the copy, so the extracted source folder can be deleted after installation and the tool still runs.
- **Shelf button and icon:** the first installation creates one button on the current Shelf using the bundled material-sphere icon (`icons/materialConvert.svg` and the 32/48 PNG resources). Reinstalling or switching modes finds the button by a stable command marker across all shelves and updates it in place, never creating duplicate managed buttons or touching unrelated buttons. The Shelf layout is saved and remains valid after restarting Maya.
- **Existing installation, backup and rollback:** the dialog displays the detected installed version and location. Replacing an existing copy asks for confirmation, moves the complete old folder including custom JSON configuration to a unique directory under the sibling `materialConvert_backups/` folder, reports the backup path and enables the new package configuration. Switching modes retains the previous folder (source or copy). Unknown folders, symbolic links, junctions, reparse points and same or nested paths are refused without modification. Failed installs restore files and the Shelf button; rollback failures are reported.
- **Version and uninstaller:** after success the installer opens the Material Builder & Converter main window automatically, whose title shows `Material Builder & Converter v1.0.0`. There is no standalone uninstaller; see the [manual uninstall steps](docs/INSTALL.md#manual-uninstall).
- **Supported:** Maya 2024+ on Windows using the PySide bundled with Maya. The tool has zero external runtime dependencies and uses `maya.cmds` only. Target renderer plug-ins are required for the materials you convert or build.

Manual launch fallback (without the Shelf button): paste this into the Script Editor (Python) of Maya, replacing `<install-folder>` with the absolute folder that contains `materialConvert`:

```python
import runpy
runpy.run_path(r"<install-folder>/materialConvert/main.py", run_name="__main__")
```

- `run_name="__main__"` is required; that is what opens the window. Replace `<install-folder>` with the folder that contains `materialConvert` (use an absolute path; the placeholder itself is not a valid directory name).
- `main.py` resolves the project root from its own path, loads the `material_convert` package by absolute path and does not add to or reorder `sys.path`. Other tools' modules are not touched.
- Running the command again closes the previous window and reloads the package. It refuses to reload while a conversion, build or validation is still running. Only this project's `material_convert` modules are refreshed.
- Older Shelf buttons that insert the project root into `sys.path` and execute `main.py` still work. Use the installer, the command above or an existing Shelf button.
- **Release package vs. source repository:** the user release package contains `install.py`, `main.py`, `material_convert/`, `config/`, `icons/`, `docs/`, `VERSION`, `README.md` and `LICENSE`. Development and verification assets such as `scripts/`, `tests/`, repository workflows and local tooling exist only in the source repository and are not included in the user release package. The verification commands below apply to a source checkout, not to an installed release.

## Features

### Material Converter

![Material Converter tab](docs/images/convert_tab.webp)

- Batch convert PBR materials between Arnold / Redshift / V-Ray
- Auto-detect material types, one-click convert all
- Supports bump/normal nodes, color correction nodes, and displacement nodes
- Cross-renderer conversion replaces upstream CC nodes in place, including intermediate chains at any depth and serial CC chains: it transfers the connected input or constant RGB (verified by readback), redirects every downstream signal plug (source material, unselected shared consumers, intermediate nodes, and exact outputs such as `outAlpha`/components) to the target CC, disconnects the replaced old links, and keeps the old node. Intermediate nodes stay in place; no clones or CC compensation nodes are created. Same-renderer conversion reuses the existing CC chain unchanged. See [CC conversion](docs/CONVERSION_SPEC.md#cc).
- **Save the scene before converting:** in-place CC replacement changes the original network and can affect unselected materials that share a CC. CC parameters keep the existing mode/encoding limits, readback checks, and WARN issues. A source CC shared across a batch is converted once and reused. Batch conversion is one Undo step; a failed material rolls back its CC rewiring and reports rollback failures, while earlier successful materials stay converted.
- Preserves roughness semantics: source channels stored as glossiness (e.g. V-Ray `reflectionGlossiness`) are inverted automatically
- Preserves normal-space semantics: object-space normal maps keep their space on targets that expose a switch, and unsupported targets are reported instead of silently downgraded
- Transactional shading-engine commit: a failed SG connection rolls the touched SGs back to their previous wiring and reports it
- Progress bar for batch conversion, single-step undo (Ctrl+Z)
- Supports 6 material types: `aiStandardSurface` / `aiOpenPBRSurface` / `RedshiftMaterial` / `RedshiftOpenPBRMaterial` / `RedshiftStandardMaterial` / `VRayMtl`

### Material Builder

![Material Builder tab](docs/images/materialBuilder_tab.webp)

- One-click build complete PBR materials from texture paths
- Supports Color / Roughness / Glossiness (inverted) / Metallic / Normal / Bump / Displacement / Opacity / Transmission / Reflection / Sheen / SSS / Emission channels
- SSS channel support (colorCorrect + layeredTexture)
- Displacement node chain support
- Material type dropdown driven by `config/material/*.json` — new materials appear automatically
- Optional "Add To Quick Select Set" toggle
- Optional "Use Full Builder Pipeline" toggle (on by default): the **Roughness channel only** goes through the full chain (colorCorrect + layeredTexture + ramp); Metallic / Opacity always connect directly

### Batch Builder

![Batch Builder tab](docs/images/batchBuilder_tab.webp)

- **Include Subfolders** scans each directory for textures using `config/texture_channels.json`. Ignore keywords exclude artwork and previews. By default, materials with the same name merge across directories. **Separate by Directory** keeps them distinct and gives duplicates editable, directory-based names.
- **Group Resolution Variants** puts `rock_BaseColor_2K` and `rock_BaseColor_4K` in one channel. By default they stay separate. Recommendations rank filename markers for bit depth, then resolution, then channel priority and stable file order. The scanner reads no image metadata. `nrm16` and `16bit` declare depth. An isolated `_16` stays in the asset name unless listed under **Standalone bit-depth tokens**.
- Search or filter **Unresolved**, **Unparsed** or **Edited** rows. **Use This Texture** confirms a recommendation or an alternative. Choosing Glossiness enables inversion, and switching back to Roughness clears it. **Assign Channel** can move a file into an existing or new group. A duplicate becomes a candidate and needs confirmation.
- **Ignore**, **Restore**, **Reset Channel**, **Rename Material** and **Undo Edit** affect only the current scan. Changing the folder, rules or grouping requires a rescan. You can cancel before discarding edits.
- **Build Selected** and **Build All** use the choices shown in **Materials to Build**. Unresolved channels use their recommendations by default. Enable **Skip Materials With Conflicts** to omit those groups. Missing chosen files skip only the affected groups. Use Maya Undo to undo the batch.
- Toggle full Builder pipeline (colorCorrect + layeredTexture + ramp, **Roughness channel only**) or simple direct connection
- Supports BaseColor / Roughness / Glossiness (inverted) / Metallic / Normal / Bump / Displacement / Opacity / Transmission / Reflection / Sheen / SSS (Translucency + Scattering) / Emission

#### Custom Channel Names

Below `Build Options` there is a **collapsed by default** panel for session-only (never written to disk) channel-name overrides and ignore tokens. Expanding it shows an `Ignore` line plus **three side-by-side editors** (grouped by channel type):

```
Color      BaseColor  =
           Transmission =
           …
Scalar     Roughness  =
           Glossiness =
           …
Geometry   Normal     =
           Bump       =
           Displacement =
Ignore     =
```

**Syntax**

| Line | Meaning |
|---|---|
| `BaseColor = d, skin` | Match this channel with **only** these words (replaces the alias list from `texture_channels.json`) |
| `BaseColor =` (empty) | Keep the aliases from `texture_channels.json` |
| `Ignore = g, metalness` | These tokens are **never read as a channel marker** and are stripped from the material name |
| `# ...` | Comment (whole line or trailing) |

- Channel names are **case-insensitive** (`basecolor` = `BaseColor`); words are comma-separated, spaces around commas are fine, empty/trailing commas are ignored.
- Applied when you click **Scan Directory** (the scanner is rebuilt); the **Colorspace** tab shares the same overrides through one `ConfigLoader`, so both tabs always agree.

**Matching rules** (identical to the aliases in `texture_channels.json`)

1. **Token equality**: `_d` matches `d`.
2. **Word + glued number**: `d100`→`d`, `s050`→`s`, `b005`→`b`, `nrm16`→`nrm`, `rough4k`→`rough`.
3. **Long words (≥4 chars) across underscores**: `met_allic`→`metallic`.
4. Short words (≤3 chars) match **whole tokens only**, so `school` never matches `col`.

**Key rule: every "letter + number" token needs a home**

Every token like `d100` / `s050` / `g025` / `b005` / `r100` / `p050` must land either in a channel line or in the `Ignore` line. **The one you leave out stays in the material name** and splits the set into a separate material.

For example (`-` is a separator, so `s050-g025` is **two** tokens):

```
concrete-45_d100.jpg        -> BaseColor
concrete-45_b010.jpg        -> Bump
concrete-45_s050-g025.jpg   -> needs both s050 and g025 handled
```

| Panel line | Material name for `concrete-45_s050-g025.jpg` |
|---|---|
| `Glossiness = s` | `concrete_45_g025` ❌ leftover |
| `Glossiness = g` | `concrete_45_s050` ❌ leftover |
| `Glossiness = s, g` | `concrete_45` ✅ |
| `Glossiness = s` + `Ignore = g` | `concrete_45` ✅ |

**Why single letters are user-supplied**

Single letters (`d`/`b`/`s`/`g`…) have no built-in table because their meaning differs per library (`_r` is reflection in one library and roughness in another) and libraries use different suffix shapes (`_top` / `_front` / `(g000)`). Written in the panel they are **ordinary aliases**:

- ✅ matched **anywhere** in the name, so `concrete-52_b005_top.jpg` and `concrete-05_s100-(g000).jpg` work too;
- ⚠️ but there is **no built-in false-positive guard**: `g1.png` or a stray `_g` in a hash name will be misread as a channel — add those to `Ignore`.

**Relation to the automatic rule**: besides the panel, the scanner treats an alias token shared by most files of a set (≥60% of ≥3 files, e.g. a `_METALNESS` suffix) as a set-wide suffix; `Ignore` is its manual counterpart.


### Colorspace

![Colorspace tab](docs/images/colorSpace_tab.webp)

- Dedicated **Colorspace** tab — the single UI entry point for all file-node color-space operations (Node Tools no longer exposes any color-space UI)
- **File Node List**: scans all scene `file` nodes into a sortable table (File Node / File Path / Colorspace / Prematch Colorspace / Diagnostic); the Diagnostic column carries the match state (e.g. `CONFLICT: ...`) and sorts by severity, not alphabetically
- **Refresh**: evaluates automatic matching for every file node **without modifying the scene**
- **Automatic Matching** driven by two drivers: **Name Driver** (channel aliases from `config/texture_channels.json`, plus the session overrides set in the Batch Builder's *Custom Channel Names* panel — the matched channel's `type` decides srgb vs raw) and **Channel Driver** (BFS-tracing all downstream connections against `commonAttributeRoles` + `config/material/*.json` expanded keywords); final states `MATCHED` / `CONFLICT` / `AMBIGUOUS` / `UNMATCHED` / `INVALID`. An alias shared by most files of the same directory (e.g. a `_METALNESS` suffix on a whole set) is treated as a set-wide suffix and not used as evidence for one file, so the channel evidence can decide; when the channel trace is truncated by depth or node budget, channel-only evidence is incomplete and downgraded to `AMBIGUOUS` (not auto-applied), while complete filename evidence can still be `MATCHED`
- **Apply Selected** / **Apply All Matched**: apply only `MATCHED` results to `file.colorSpace` (single undo chunk); before writing, each row is re-matched and changed suggestions are counted as `stale` and not applied; `CONFLICT` / `AMBIGUOUS` / `UNMATCHED` / `INVALID` are never auto-applied
- **Manual Colorspace Assignment**: pick from the actual Maya input spaces and apply to selected rows only — never alters matcher rules or config
- Selecting a row syncs the Maya selection to the corresponding file node(s); utility button sets `ignoreColorSpaceFileRules` on all file nodes

### Node Tools

![Node Tools tab](docs/images/nodeTools_tab.webp)

- **Select Nodes**: Batch select by type (material/file/bump/layeredTexture/CC), excluding default materials
- **Rename Shading Engine**: Batch rename SG to match material names
- **Create File From P2D**: create a `file` node from the selected `place2dTexture`, copying the 2D transform attributes and UV/filter connections

### Log

![Log tab](docs/images/log_tab.webp)

- Global structured log viewer with level, source, and text filters
- Opening the log leaves the Maya selection unchanged. To select the nodes involved in a particular finding, right-click its log entry and choose **Select Node**.
- **Config Validation** controls for checking all JSON config spelling against actual Maya node types (materials / `bumpNormal.json` / `colorCorrection/`) plus full registry and cross-reference validation (`renderers.json`)
- Creates temporary nodes to check `node_type` and every mapped attribute (incl. prerequisites, invert and displacement), then cleans up
- Renderers without an installed plugin are auto-loaded when possible, otherwise skipped entirely (never misreported as spelling errors)

## Architecture

### Data Flow
```
Source material → [Source JSON config] → Universal format → [Target JSON config] → Target material
```

### Key Design Principles
- **Config-driven**: All renderer mappings defined in JSON files, zero hardcoded attribute names in Python code
- **Config-driven CC types**: Color-correction node detection reads the node types defined in `config/colorCorrection/`; under a currently supported renderer, adding a configured CC node type requires no Python type-list update
- **Config-driven extension**: `config/renderers.json` is the single source for valid renderer IDs, node naming abbreviations (`short_name`), the Alpha Is Luminance policy (`alpha_is_luminance`) and Maya native groups (`native`). Adding a material type means adding `config/material/<NodeType>.json`; adding a renderer within the existing generic conversion capabilities (attribute/CC/bump mappings, Maya `file` + `p2d` texture chain, implemented Builder channel strategies) means registering it and adding material plus optional bumpNormal/CC/displacement JSON—no Python changes. New Builder channel strategies, CC codecs/algorithms, or renderer-provided texture nodes still require extending Python code and tests.
- **Modular converters**: 4 independent modules handle attribute transfer, bump/normal, color correction, and displacement
- **Domain-layered core**: `material_convert.core` is split into `config`, `scene`, `texture`, `conversion`, `builder`, and `colorspace` subpackages; one-way dependencies, relative internal imports and offline-safe pure modules are enforced by `tests/test_core_architecture.py`
- **Unified imports**: PySide version detection centralized in `material_convert/ui/__init__.py`
- **Isolated startup** loads and refreshes the `material_convert` package by path, preserving other tools’ modules and Python search order.
- **Logging**: Unified structured logger (ERROR/WARN/SKIP/INFO/DEBUG/OK) with ring buffer; the visible Log tab mirrors the buffer via the single-consumer `drain()` API, removing rows evicted from the buffer. Log rows that carry nodes can right-click `Select Node(s)` to select them directly. Logger and UI model both retain at most `DEFAULT_MAX_RECORDS` (20,000) records

## Project Structure

```
materialConvert/
├── .github/
│   └── workflows/                        # GitHub Actions
│       ├── test.yml                      # pytest, logging guard and release source validation
│       └── release.yml                   # manual/tag package build and tag-triggered draft release
├── config/                               # JSON configuration files
│   ├── material/                         # Renderer material attribute mappings
│   │   ├── aiOpenPBRSurface.json
│   │   ├── aiStandardSurface.json
│   │   ├── common.json                   # Universal PBR parameters and color-weight relationships
│   │   ├── RedshiftMaterial.json
│   │   ├── RedshiftOpenPBRMaterial.json
│   │   ├── RedshiftStandardMaterial.json
│   │   └── VRayMtl.json
│   ├── renderers.json                    # Renderer registry, abbreviations and Alpha Is Luminance policy
│   ├── builder_naming.json               # Material Builder naming conventions
│   ├── bumpNormal.json                   # Bump/normal node mappings
│   ├── colorCorrection/                  # Color correction node mappings
│   │   ├── aiColorCorrect.json
│   │   ├── colorCorrect.json
│   │   ├── common.json
│   │   ├── RedshiftColorCorrection.json
│   │   └── VRayColorCorrection.json
│   ├── colorSpace.json                   # Color space auto-match rules
│   └── texture_channels.json             # Batch Builder filename-to-channel rules
├── docs/                                 # Documentation
│   ├── images/                           # README preview screenshots (one per tab)
│   ├── CC_VERIFICATION.md                # Color correction conversion verification
│   ├── CC_VERIFICATION_zh.md             # 中文版颜色校正转换验证报告
│   ├── CHANGELOG.md                      # Changelog
│   ├── CHANGELOG_zh.md                   # 中文版更新日志
│   ├── CONFIG_GUIDE.md                   # Renderer JSON config authoring guide
│   ├── CONFIG_GUIDE_zh.md                # 渲染器 JSON 配置编写指南（中文版）
│   ├── CONVERSION_SPEC.md                # Full conversion specification
│   ├── CONVERSION_SPEC_zh.md             # 中文版转换规格说明
│   ├── INSTALL.md                        # Installation, upgrade and manual uninstall
│   ├── INSTALL_zh.md                     # 安装、升级与手动卸载（中文版）
│   ├── README_zh.md                      # 中文版 README
│   ├── TEST_REPORT_KB3D.md               # Storefronts conversion test report
│   └── TEST_REPORT_KB3D_zh.md            # Storefronts 材质转换测试报告
├── icons/                                # Standalone material-sphere Shelf icon
│   ├── materialConvert.svg
│   ├── materialConvert-32.png
│   └── materialConvert-48.png
├── material_convert/
│   ├── core/                             # Core engine
│   │   ├── builder/                      # Builder domain
│   │   │   ├── __init__.py
│   │   │   ├── batch_builder.py          # Batch build orchestration
│   │   │   ├── context.py                # Material Builder shared state
│   │   │   ├── material_builder.py       # Material Builder core logic
│   │   │   └── results.py                # BuildResult result model
│   │   ├── colorspace/                   # Color-space matching domain
│   │   │   ├── __init__.py
│   │   │   ├── channel_driver.py         # Downstream channel BFS tracing
│   │   │   ├── matcher.py                # ColorSpaceMatcher orchestrator
│   │   │   ├── models.py                 # Match result models / state enums (pure Python)
│   │   │   ├── name_driver.py            # Filename-based role driver (pure Python)
│   │   │   └── resolver.py               # Role -> actual Maya colorspace resolver
│   │   ├── config/                       # Configuration domain
│   │   │   ├── __init__.py
│   │   │   ├── cc_encoding.py            # CC encoding table shared by schema and loader
│   │   │   ├── loader.py                 # JSON config parser
│   │   │   ├── renderer_registry.py      # Shared renderer registry parser/defaults (pure Python)
│   │   │   ├── schema.py                 # Offline JSON structure validation (pure Python)
│   │   │   └── validator.py              # JSON config validation (Log tab)
│   │   ├── conversion/                   # Material conversion domain
│   │   │   ├── __init__.py
│   │   │   ├── attribute.py              # Attribute collection & transfer
│   │   │   ├── bump.py                   # Bump/normal conversion
│   │   │   ├── bump_reader.py            # Shared bump and normal network inspection
│   │   │   ├── cc.py                     # Color correction conversion
│   │   │   ├── cc_mapping.py             # Pure-Python CC mapping and target-mode selection
│   │   │   ├── cc_parameters.py          # Pure-Python CC parameter contract and read states
│   │   │   ├── converter.py              # MaterialConverter dispatcher
│   │   │   ├── displacement.py           # Displacement conversion
│   │   │   ├── results.py                # ConversionResult / TransferOutcome models
│   │   │   └── rules.py                  # Shared weight and channel rules
│   │   ├── scene/                        # Scene utilities domain
│   │   │   ├── __init__.py
│   │   │   ├── node_utils.py             # Maya node utility functions
│   │   │   └── prerequisites.py          # Renderer prerequisite handling
│   │   ├── texture/                      # Texture domain
│   │   │   ├── __init__.py
│   │   │   ├── candidates.py             # Texture candidates and channel options
│   │   │   ├── filename_match.py         # Shared filename -> texture-channel matching rules
│   │   │   ├── model.py                  # Texture data model
│   │   │   └── scanner.py                # Directory scanning / filename-to-channel parsing
│   │   ├── __init__.py                   # Lazy public core API facade
│   │   └── logger.py                     # Unified logging module
│   ├── ui/                               # User interface
│   │   ├── tabs/                         # Six functional tabs
│   │   │   ├── __init__.py
│   │   │   ├── batch_builder_tab.py      # Batch Builder
│   │   │   ├── builder_tab.py            # Material Builder
│   │   │   ├── colorspace_tab.py         # Colorspace (file-node color-space management)
│   │   │   ├── converter_tab.py          # Material conversion
│   │   │   ├── log_tab.py                # Log (global log viewer + config validation)
│   │   │   └── node_tools_tab.py         # Node Tools
│   │   ├── __init__.py
│   │   ├── feedback.py                   # Best-effort operation feedback decorator
│   │   ├── log_panel.py                  # Embedded global log viewer (polling, filters, QTableView)
│   │   ├── main_window.py                # Main window (QMainWindow + QTabWidget)
│   │   ├── operation_state.py            # Re-entrancy guard for UI operations (busy state)
│   │   ├── styles.py                     # QSS dark theme
│   │   └── widgets.py                    # Shared target-combo population helper
│   └── __init__.py
├── scripts/                              # Repository maintenance and release scripts
│   ├── build_release.py                  # Whitelist release ZIP + SHA256 builder/validator
│   ├── check_no_silent_pass.py           # CI guard: no silent except/print in core/ui
│   └── verify_release_package.py         # Isolated mayapy profile package verification
├── tests/                                # Test suites
│   ├── mayapy/                           # Maya integration tests (local, not in CI)
│   ├── conftest.py                       # Stubs maya.cmds for the pure suite
│   ├── launcher_smoke.py                 # Window isolation and reload checks
│   ├── README.md                         # Test layout and coverage table
│   ├── support.py                        # Shared mayapy harness (standalone + plugins)
│   ├── test_installer.py                 # Drag-and-drop installer dialog and transaction tests
│   ├── test_release_build.py             # Release whitelist, SHA256 and workflow tests
│   └── test_*.py                         # Python and Qt tests
├── .gitignore                            # Ignored caches / local tooling dirs / release output
├── AGENTS.md                             # AI Agent development guide
├── LICENSE
├── VERSION                               # Release version (v1.0.0)
├── install.py                            # Drag-and-drop installer (in-place / copy)
├── main.py                               # Entry script
├── pytest.ini                            # pytest config (ignores tests/mayapy)
├── README.md                             # This file (English)
└── requirements-dev.txt                  # Dev/CI-only deps (pytest, PySide6)
```

## Documentation

- [INSTALL.md](docs/INSTALL.md) — Installation, upgrade and manual uninstall
- [INSTALL_zh.md](docs/INSTALL_zh.md) — 安装、升级与手动卸载（中文版）
- [CONVERSION_SPEC.md](docs/CONVERSION_SPEC.md) — Full conversion specification
- [CONVERSION_SPEC_zh.md](docs/CONVERSION_SPEC_zh.md) — 中文版转换规格说明
- Color correction conversion verification — [English](docs/CC_VERIFICATION.md) · [简体中文](docs/CC_VERIFICATION_zh.md)
- [CONFIG_GUIDE.md](docs/CONFIG_GUIDE.md) — Renderer JSON config authoring guide
- [CONFIG_GUIDE_zh.md](docs/CONFIG_GUIDE_zh.md) — 渲染器 JSON 配置编写指南（中文版）
- Color correction conversion — [English](docs/CONVERSION_SPEC.md#cc) · [简体中文](docs/CONVERSION_SPEC_zh.md#cc)
- Changelog — [English](docs/CHANGELOG.md) · [简体中文](docs/CHANGELOG_zh.md)
- KitBash3D Storefronts conversion test report — [English](docs/TEST_REPORT_KB3D.md) · [简体中文](docs/TEST_REPORT_KB3D_zh.md)

## Development

- Pure-Python tests (no Maya required): `python -m pytest tests/ -v`
- Maya integration tests (local, requires Maya): `mayapy -m unittest discover -s tests/mayapy -t tests -v` (see `tests/README.md`)
- CI (`.github/workflows/test.yml`) runs the pure pytest suite, `scripts/check_no_silent_pass.py` and release source validation on Ubuntu + Python 3.11 + PySide6 for pushes to `main` and pull requests; the mayapy suite is not part of CI
- Release package validation and local build: `python scripts/build_release.py --validate-only`, then `python scripts/build_release.py --output dist`
- Release package verification in throwaway Maya profiles: `python scripts/verify_release_package.py --archive dist/materialConvert_v1.0.0.zip` (optional `--mayapy` path)
- `.github/workflows/release.yml` builds the package once for manual runs and `v*` tags using read-only default permissions; on `v*` tags a separate job with `contents: write` reuses the uploaded archive, checksum sidecar and extracted release notes to create a draft GitHub release.

## License

MIT
