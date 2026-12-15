# PBR Material Converter

**English** | [简体中文](docs/README_zh.md)

**Conversion Specification:** [English](docs/CONVERSION_SPEC.md) | [简体中文](docs/CONVERSION_SPEC_zh.md)

**Renderer JSON Config Guide:** [English](docs/CONFIG_GUIDE.md) | [简体中文](docs/CONFIG_GUIDE_zh.md)

Maya toolkit for PBR material conversion, building, and scene management across Arnold / Redshift / V-Ray.

## Installation

Place the entire project folder anywhere. Use the following Python command for a Maya Shelf button, replacing the path with your own.

```python
import runpy
runpy.run_path(r"C:\tools\materialConvert\main.py", run_name="__main__")
```

On Windows, double-click `copy_launch.bat` to copy the command. Older buttons that insert the project root into `sys.path` and execute `main.py` still work. Switch to the command above to avoid changing the import order for other tools.

**Supported**: Maya 2024+
**Requires**: none (zero external dependencies, pure `maya.cmds` API)

## Features

### Material Converter

![Material Converter tab](docs/images/convert_tab.webp)

- Batch convert PBR materials between Arnold / Redshift / V-Ray
- Auto-detect material types, one-click convert all
- **Preview Conversion** shows a read-only preflight below **Conversion Settings**. Select a row on the left to inspect its details on the right. Drag the divider to adjust the column widths. It checks shading engine wiring, shared textures, channel settings and plugin availability without loading plugins, changing selection or writing to the scene. Some checks require a real conversion.
- **Convert Selected** starts with only `Ready` checked. Review the details before opting in to a `Warning`. Fix `Blocked` items and preview again. `Skipped` materials already match the target. Execution rechecks each source and skips stale items with a reason in the log. **Convert All Materials** remains available without preview.
- Supports bump/normal nodes, color correction nodes, and displacement nodes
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
- **Automatic Matching** driven by two drivers: **Name Driver** (channel aliases from `config/texture_channels.json`, plus the session overrides set in the Batch Builder's *Custom Channel Names* panel — the matched channel's `type` decides srgb vs raw) and **Channel Driver** (BFS-tracing all downstream connections against `commonAttributeRoles` + `config/material/*.json` expanded keywords); final states `MATCHED` / `CONFLICT` / `AMBIGUOUS` / `UNMATCHED` / `INVALID`. An alias shared by most files of the same directory (e.g. a `_METALNESS` suffix on a whole set) is treated as a set-wide suffix and not used as evidence for one file, so the channel evidence can decide
- **Apply Selected** / **Apply All Matched**: apply only `MATCHED` results to `file.colorSpace` (single undo chunk); `CONFLICT` / `AMBIGUOUS` / `UNMATCHED` / `INVALID` are never auto-applied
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
- Select a row in **Conversion Preview** and click **View in Log**. The Log tab clears the text search, switches to the **Dry Run** preset and highlights the first entry for that material in this run. The checkboxes control conversion only.
- Choose **Dry Run** under **View** or `DryRun` under **Source** to review earlier previews still in the session log. If the entry was cleared or expired, run **Preview Conversion** again.
- Opening the log leaves the Maya selection unchanged. To select the nodes involved in a particular finding, right-click its log entry and choose **Select Node**.
- Config Validation controls for checking all JSON config spelling against actual Maya node types (materials / `bumpNormal.json` / `colorCorrection.json`)
- Creates temporary nodes to check `node_type` and every mapped attribute (incl. prerequisites, invert and displacement), then cleans up
- Renderers without an installed plugin are auto-loaded when possible, otherwise skipped entirely (never misreported as spelling errors)

## Architecture

### Data Flow
```
Source material → [Source JSON config] → Universal format → [Target JSON config] → Target material
```

### Key Design Principles
- **Config-driven**: All renderer mappings defined in JSON files, zero hardcoded attribute names in Python code
- **Config-driven CC types**: Color-correction node detection reads the node types defined in `config/colorCorrection.json`; adding a configured CC type requires no Python type-list update
- **Easy extension**: Adding new renderer support = add JSON file in `config/material/`, no code changes needed
- **Modular converters**: 4 independent modules handle attribute transfer, bump/normal, color correction, and displacement
- **Unified imports**: PySide version detection centralized in `material_convert/ui/__init__.py`
- **Isolated startup** loads and refreshes the `material_convert` package by path, preserving other tools’ modules and Python search order.
- **Logging**: Unified structured logger (ERROR/WARN/SKIP/INFO/DEBUG/OK) with ring buffer; the visible Log tab mirrors the buffer via the single-consumer `drain()` API, removing rows evicted from the buffer. Log rows that carry nodes can right-click `Select Node(s)` to select them directly. Logger and UI model both retain at most `DEFAULT_MAX_RECORDS` (20,000) records

## Project Structure

```
materialConvert/
├── .github/
│   └── workflows/                        # GitHub Actions
│       └── test.yml                      # Run tests and logging checks
├── config/                               # JSON configuration files
│   ├── material/                         # Renderer material attribute mappings
│   │   ├── aiOpenPBRSurface.json
│   │   ├── aiStandardSurface.json
│   │   ├── common.json                   # Universal PBR parameters and color-weight relationships
│   │   ├── RedshiftMaterial.json
│   │   ├── RedshiftOpenPBRMaterial.json
│   │   ├── RedshiftStandardMaterial.json
│   │   └── VRayMtl.json
│   ├── builder_naming.json               # Material Builder naming conventions
│   ├── bumpNormal.json                   # Bump/normal node mappings
│   ├── colorCorrection.json              # Color correction node mappings
│   ├── colorSpace.json                   # Color space auto-match rules
│   └── texture_channels.json             # Batch Builder filename-to-channel rules
├── docs/                                 # Documentation
│   ├── images/                           # README preview screenshots (one per tab)
│   ├── CHANGELOG.md                      # Changelog
│   ├── CHANGELOG_zh.md                   # 中文版更新日志
│   ├── CONFIG_GUIDE.md                   # Renderer JSON config authoring guide
│   ├── CONFIG_GUIDE_zh.md                # 渲染器 JSON 配置编写指南（中文版）
│   ├── CONVERSION_SPEC.md                # Full conversion specification
│   ├── CONVERSION_SPEC_zh.md             # 中文版转换规格说明
│   ├── README_zh.md                      # 中文版 README
│   ├── TEST_REPORT_KB3D.md               # Storefronts conversion test report
│   └── TEST_REPORT_KB3D_zh.md            # Storefronts 材质转换测试报告
├── material_convert/
│   ├── core/                             # Core engine
│   │   ├── converters/                   # Business conversion modules
│   │   │   ├── __init__.py
│   │   │   ├── attribute.py              # Attribute collection & transfer
│   │   │   ├── bump.py                   # Bump/normal conversion
│   │   │   ├── cc.py                     # Color correction conversion
│   │   │   └── displacement.py           # Displacement conversion
│   │   ├── __init__.py
│   │   ├── batch_builder.py              # Batch build orchestration
│   │   ├── builder_context.py            # Material Builder shared state
│   │   ├── bump_reader.py                # Shared bump and normal network inspection
│   │   ├── colorspace.py                 # Color-space match core (name/channel drivers + resolver + matcher)
│   │   ├── config_loader.py              # JSON config parser
│   │   ├── config_schema.py              # Offline JSON structure validation (pure Python)
│   │   ├── config_validator.py           # JSON config validation (Log tab)
│   │   ├── conversion_preview.py         # Read-only conversion preview and revalidation
│   │   ├── conversion_rules.py           # Shared weight and channel rules for preview and conversion
│   │   ├── converter.py                  # MaterialConverter dispatcher
│   │   ├── filename_match.py             # Shared filename -> texture-channel matching rules
│   │   ├── logger.py                     # Unified logging module
│   │   ├── material_builder.py           # Material Builder core logic
│   │   ├── node_utils.py                 # Maya node utility functions
│   │   ├── prerequisites.py              # Renderer prerequisite handling
│   │   ├── results.py                    # ConversionResult / BuildResult result models
│   │   ├── texture_candidates.py         # Texture candidates and channel options
│   │   ├── texture_model.py              # Texture data model
│   │   └── texture_scanner.py            # Directory scanning / filename-to-channel parsing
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
│   │   ├── conversion_preview_panel.py   # Inline conversion preview
│   │   ├── feedback.py                   # Best-effort operation feedback decorator
│   │   ├── log_panel.py                  # Embedded global log viewer (polling, filters, QTableView)
│   │   ├── main_window.py                # Main window (QMainWindow + QTabWidget)
│   │   ├── operation_state.py            # Re-entrancy guard for UI operations (busy state)
│   │   ├── styles.py                     # QSS dark theme
│   │   └── widgets.py                    # Shared target-combo population helper
│   └── __init__.py
├── scripts/                              # Repository maintenance scripts
│   └── check_no_silent_pass.py           # CI guard: no silent except/print in core/ui
├── tests/                                # Test suites
│   ├── mayapy/                           # Maya integration tests (local, not in CI)
│   ├── conftest.py                       # Stubs maya.cmds for the pure suite
│   ├── launcher_smoke.py                 # Window isolation and reload checks
│   ├── README.md                         # Test layout and coverage table
│   ├── support.py                        # Shared mayapy harness (standalone + plugins)
│   └── test_*.py                         # Python and Qt tests
├── .gitignore                            # Ignored caches / local tooling dirs
├── AGENTS.md                             # AI Agent development guide
├── copy_launch.bat                       # Double-click to copy launch command
├── LICENSE
├── main.py                               # Entry script
├── pytest.ini                            # pytest config (ignores tests/mayapy)
├── README.md                             # This file (English)
└── requirements-dev.txt                  # Dev/CI-only deps (pytest, PySide6)

```

## Documentation

- [CONVERSION_SPEC.md](docs/CONVERSION_SPEC.md) — Full conversion specification
- [CONVERSION_SPEC_zh.md](docs/CONVERSION_SPEC_zh.md) — 中文版转换规格说明
- [CONFIG_GUIDE.md](docs/CONFIG_GUIDE.md) — Renderer JSON config authoring guide
- [CONFIG_GUIDE_zh.md](docs/CONFIG_GUIDE_zh.md) — 渲染器 JSON 配置编写指南（中文版）
- Changelog — [English](docs/CHANGELOG.md) · [简体中文](docs/CHANGELOG_zh.md)
- KitBash3D Storefronts conversion test report — [English](docs/TEST_REPORT_KB3D.md) · [简体中文](docs/TEST_REPORT_KB3D_zh.md)

## Development

- Pure-Python tests (no Maya required): `python -m pytest tests/ -v`
- Maya integration tests (local, requires Maya): `mayapy -m unittest discover -s tests/mayapy -t tests -v` (see `tests/README.md`)
- CI (`.github/workflows/test.yml`) runs only the pure pytest suite plus `scripts/check_no_silent_pass.py` on Python 3.11 + PySide6; the mayapy suite is not part of CI

## License

MIT
