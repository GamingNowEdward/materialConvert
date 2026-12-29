# Architecture

**English** | [简体中文](ARCHITECTURE_zh.md)

[Home](../../README.md)

Related documentation:

- Testing: [English](TESTING.md) · [简体中文](TESTING_zh.md)
- Configuration reference: [English](../reference/CONFIGURATION.md) · [简体中文](../reference/CONFIGURATION_zh.md)
- Conversion reference: [English](../reference/CONVERSION.md) · [简体中文](../reference/CONVERSION_zh.md)
- Color correction reference: [English](../reference/COLOR_CORRECTION.md) · [简体中文](../reference/COLOR_CORRECTION_zh.md)
- Material verification: [English](../verification/MATERIALS.md) · [简体中文](../verification/MATERIALS_zh.md)
- Color correction verification: [English](../verification/COLOR_CORRECTION.md) · [简体中文](../verification/COLOR_CORRECTION_zh.md)

## Scope and package boundary

The tool runs inside Maya using Maya's bundled Python, PySide and `maya.cmds`, with no external runtime dependencies. The user release package contains `install.py`, `main.py`, `material_convert/`, `config/`, `icons/`, `docs/`, `VERSION`, `README.md` and `LICENSE`. Development and verification assets such as `scripts/`, `tests/`, `.github/` and local tooling exist only in the source repository and are not shipped in the release package.

The core has no renderer-specific branches or dedicated renderer modules. All renderers are described by the same configuration families and pass through the same conversion, building, validation and color-correction pipelines. Renderer identity and renderer-level policy come from `config/renderers.json`; node-level mappings come from `config/material/`, `config/bumpNormal.json` and `config/colorCorrection/`.

## Startup and isolated loading

`main.py` resolves the project root by checking project-specific marker files (`material_convert/__init__.py`, `material_convert/ui/main_window.py`, `material_convert/core/config/__init__.py`, `config/renderers.json` and `config/material/common.json`). It first checks `__file__`, then entries already on `sys.path` for legacy execution contexts where `__file__` is absent or stale; a directory without the markers is rejected.

- The package is loaded from its absolute path with `importlib.util.spec_from_file_location`; `sys.path` is never modified or reordered.
- Foreign modules that merely share the `material_convert` name or live outside a valid project root are detected and never unloaded. Only modules physically owned by this project's package copies are removed before a reload.
- A reload closes the previous window first. `close_previous` refuses when the previous window is busy, so an active operation cannot lose its modules mid-flight.
- The live window is stashed on the `QApplication` instance with a stable object name, so it survives package reloads and module globals being replaced.
- `main.py` exposes `show()` and opens the window only when executed with `run_name="__main__"`.
- When no valid project root is found, the launcher reports the problem to stderr because the project logger is not available yet.

`material_convert.core.__init__` is a lazy public facade with five entry points: `ConfigLoader`, `MaterialConverter`, `node_utils`, `apply_prerequisites` and `apply_attr_prerequisites`. Lazy loading lets pure Python modules load without importing `maya.cmds`. All UI modules obtain Qt, shiboken and Maya modules through `material_convert/ui/__init__.py`, which probes PySide2 first, then PySide6, and optional shiboken2/shiboken6.

## Core domains and dependency rules

`material_convert.core` is split into seven domains plus the root logger. Internal imports inside core are relative, and no legacy flat modules or forwarding shims remain.

| Domain | Responsibility | Allowed core dependencies |
|---|---|---|
| `config` | JSON loading and typed config objects, renderer registry, offline schema validation, CC encoding table, runtime configuration validator | None (logger allowed) |
| `scene` | Maya node utilities, prerequisites, config-driven metallic approximation, read-only texture statistics | `config` |
| `texture` | Shared filename/channel matching, directory scanner, editable scan model, candidates and build plans | `config` |
| `conversion` | Material conversion orchestration, attributes, bump/normal, CC, displacement, shared rules, result models and pure CC encoding/mapping/parameter logic | `config`, `scene` |
| `builder` | Material Builder, Batch Builder, shared builder context, build result models | `config`, `scene` |
| `colorspace` | Name driver (pure), downstream channel BFS driver, color-space resolver and matching orchestrator | `config`, `scene`, `texture` |
| `reporting` | Operation report sessions, structured event consumption, Markdown formatting, privacy redaction and history persistence | `conversion`, `builder` (result models only) |
| root `logger` | Structured, bounded in-process logging | None |

Additional dependency rules:

- Any domain may use the root `logger`.
- Core never imports the UI layer (`material_convert.ui`), never uses top-level imports such as `core`, `ui`, `main` or `material_convert`, and never resolves dynamic/relative imports outside `material_convert.core`.
- Pure modules (`colorspace/models.py`, `colorspace/name_driver.py`, `config/schema.py`, `config/renderer_registry.py`, `config/cc_encoding.py`, `conversion/results.py`, `conversion/cc_mapping.py`, `conversion/cc_parameters.py`, `conversion/cc_algorithms.py`, `conversion/rules.py`, `builder/results.py`, `reporting/*`) work without Maya or Qt. Offline tests verify this in a clean subprocess that blocks `maya` and PySide imports, and verify that the root `config/` directory is resolved from the package location.
- `tests/test_core_architecture.py` enforces these boundaries with AST checks. Changing a dependency direction requires changing the architecture test and is treated as a deliberate design decision.

## Configuration and validation

### Renderer registry

`config/renderers.json` is the single source of truth for valid renderer IDs and renderer-level policy. Each entry may declare:

- `short_name`: node-naming abbreviation used in generated names; defaults to the renderer ID.
- `alpha_is_luminance`: whether the target renderer receives the Alpha Is Luminance fix; defaults to `true`.
- `native`: marks a Maya-native group that may exist without a material config and cannot be used as `material.renderer`.
- `surface_slot` / `displacement_slot`: shading-engine slots, defaulting to `surfaceShader` / `displacementShader`. Missing slots on a scene SG fall back to the standard slots.
- `native_patterns`: node types considered foreign to other renderers for compatibility checks.

`core/config/renderer_registry.py` defines the accepted fields, defaults, duplicate-key detection and atomic registry validation shared by the offline schema and `ConfigLoader`. Registry errors are logged as ERROR and prevent publication of material, bump/normal and CC configs, while non-renderer configs still load.

### Material, bump/normal and color correction configs

- `config/material/common.json` defines the universal PBR attribute groups and `color_weight_pairs` that relate color channels to weight attributes.
- `config/material/<NodeType>.json` contains `material` metadata (`node_type`, `uiPanel_display_name`, `renderer`, optional `plugin`, `short_name`, `output`, `prerequisites`, `builder_prerequisites`, `invert`, `fold_weight`, `emission_scale`, `limitations`, `metallic_model`) plus mapping sections and an optional `displacement` section. Unknown or native renderers and invalid conversion rules reject the material entry.
- `config/bumpNormal.json` defines bump and normal mappings per renderer with shared `common` defaults. Mappings can declare mode-switch values, `normal_space` switch values and `normal.extra_nodes` (inheriting `file_source`). Every declared field has a consumer in the conversion or builder code.
- `config/colorCorrection/common.json` defines universal CC parameters. Each other file is named after its Maya `node_type` and declares renderer, plugin, `default_target`, input/output attributes, optional `output_roles` and `input_mask`, `target_modes` and modes with switch conditions, parameter mappings, encodings, algorithms, ranges, `writable`, `accepts`, `derived` and `target_only`. `ConfigLoader` publishes typed configs and two indexes: `cc_by_node_type` (source detection across all configured CC node types) and `cc_target_by_renderer` (one default target per renderer for conversion and building).
- `config/builder_naming.json` declares generated node prefixes/suffixes, layered texture defaults and full-chain ramp stops. `config/colorSpace.json` defines role aliases and universal source attribute keywords. `config/texture_channels.json` defines filename channel aliases grouped by channel type, priorities, common attributes, ignored keywords and extensions.

### Loading, validation and session overrides

`ConfigLoader` loads the registry first, then `material/common.json`, materials sorted by filename, `bumpNormal.json`, color correction, builder naming, color space and texture channels. A failed directory or registry is atomic: partially validated configs are not published. Duplicate `node_type` entries keep the first sorted filename and log an ERROR.

Offline schema validation in `core/config/schema.py` checks JSON structure, required/unknown fields, types, duplicate node types, cross references, conversion rules, `normal_space` values, CC parameter/mode/encoding/algorithm combinations, ranges, `writable`, unique default targets and builder naming lengths. It returns `ConfigIssue` objects with filename and field path and does not depend on Maya.

Runtime validation in `core/config/validator.py` runs the offline checks first, then creates temporary Maya nodes to verify node types, mapped attributes, prerequisites, invert, `emission_scale` (checking existence and numeric/boolean type through attribute queries on the settings node type), displacement and CC attributes/values/enums/ranges, and cleans the temporary nodes up. Plugins are queried and auto-loaded when possible; an unavailable plugin marks its group SKIP and skips it without producing ERROR/WARN. SKIP counts are reported separately and are not failures.

Session-only channel-name overrides from the Batch Builder UI are stored on the shared `ConfigLoader` via `set_session_overrides` and never written to disk. The scanner is rebuilt with the overrides, and the Colorspace matcher rebuilds its name driver from the same loader.

## Conversion data flow

At the highest level, conversion is:

```
source material attributes
  -> source material JSON (renderer, attribute map, rules)
  -> universal attribute values and classified networks
  -> target material JSON (renderer, attribute map, rules)
  -> target material network
  -> transactional shading-engine commit
```

`MaterialConverter.convert()` performs the following stages:

1. Identify the source Maya node type and resolve source/target `MaterialConfig` objects and renderer IDs. Identification or config failures return a failed `ConversionResult` with a reason.
2. Collect mapped universal source attributes, apply automatic zeroing for black color values and report configured channel limitations. Resolve `material.invert` declarations into universal attributes to invert.
3. Enumerate all shading engines fed by the source material's configured output attribute before creating any target node. A query failure aborts conversion; a floating material has zero SGs and is not a failure. Failure to apply target material prerequisites aborts.
4. Create the target material with `cmds.shadingNode(..., asShader=True)` named from the source material and `material.short_name`, mark it created, apply configured prerequisites, then convert sub-networks:
   - Bump/normal conversion detects independent, shared-type and embedded nodes; issue-only limitations such as an unsupported normal space are reported; critical failures abort before SG commit.
   - Cross-renderer CC chains are collected and replaced in place; same-renderer conversion reuses the existing chain.
   - Displacement is prepared for cross-renderer conversion before any SG is touched.
   - Attribute transfer copies generic values, handles color weight pairs, folded weights and the `emission_scale` divisor multiplier (one lazy settings snapshot per batch, reread for standalone conversions, cleared on completion or exception), handles vector/scalar broadcast rules, and transfers texture/CC chains. Except for `reverse` on connected glossiness, Converter creates no node for scaling, folding or compensation: constants compute directly, dynamic connections keep usable upstream and log per-material WARN issues, and existing upstream nodes stay unchanged. It invokes the config-driven metallic model when the target material declares one.
5. CC conversion treats the color-correction graph as a transaction per material. Source CC nodes are detected from `listHistory` at any upstream depth. Pure-Python mapping decodes source modes/parameters, selects target modes and writes/reads back target switches and parameters. Cross-renderer replacement transfers the upstream input or constant RGB (verified by readback), redirects every downstream signal plug (source material, unselected shared consumers, intermediate nodes and exact outputs such as alpha/components) to the target CC, disconnects replaced old links, and keeps old nodes. Missing target output roles fail with `output_role_missing`; target renderer without CC config bypasses a direct connected CC when possible or reports unsupported indirect chains. Parameter write/readback problems are generally WARN issues, except failed recovery of a derived parameter group is critical (`recovery_failed`). A succeeded source CC is reused within one batch; failures roll back that material's rewired edges and report rollback failures.
6. Metallic-model approximation uses only existing scene nodes and static PNG statistics when configured: it may set constants or map a verified single-channel grayscale texture, never creates helper or compensation nodes, never edits source `file` nodes or shared texture settings, and reports every approximation or rejected reverse inference as a WARN issue. Texture statistics accept only simple, static, absolute-path PNG files with bounded size and supported formats, reading only the summary needed.
7. Commit shading-engine wiring as a transaction:
   - Resolve each SG's source/target surface and displacement slots from the renderer registry, falling back to standard slots when a custom slot does not exist.
   - Snapshot every relevant slot's upstream connection first. If any snapshot read fails, abort before rewiring anything (`reason = "failed to snapshot shading engine wiring"`, `sg_failures`, `wired = 0`, converted target reported as unwired).
   - Refuse to overwrite a target slot connected to an unrelated node; abort before rewiring.
   - Rewire surface connections, then apply the prepared displacement plan. If either fails, restore only the slots actually touched by this commit, record `restored`, `sg_failures` and `wired_before_rollback`, set `wired = 0` and `converted = False`.
   - On success set `converted = True` and `wired = total_sgs` (or zero for a floating material). Under the all-or-nothing policy `partially_wired` remains a modeled state that is not reachable by a successful atomic commit.
8. After a successful commit, apply the target renderer's Alpha Is Luminance policy to mapped target attributes, avoiding opacity, tracing upstream file nodes and excluding cross-renderer exports of metallic-model sources so shared source textures are not modified. Failures are WARN issues.
9. Return a `ConversionResult`. `summarize_results()` classifies skipped, failed, unwired, converted, partial-wired and with-issues outcomes; unwired is checked before generic failure so created-but-not-wired materials are counted as failures and never as plain successes.

Batch conversion (`convert_all`) wraps all materials in one Maya undo chunk, isolates each material so one failure cannot abort the batch, shares batch-scoped caches, and calls `on_progress(done, total, result)` on the calling thread after each material. Exceptions raised by the progress callback are logged as WARN and ignored. A skipped material (already the target type or unidentifiable) returns a skipped `ConversionResult`.

### Maya node invariants

- All scene operations use `maya.cmds` and `"node.attr"` plugs; pymel is never used.
- Shaders and utilities are created with `cmds.shadingNode(asShader=True)` / `asUtility=True` (textures likewise with the appropriate type), so Hypershade registers them. `cmds.createNode` is never used for final nodes.
- Old source materials, bump/CC/displacement nodes are never deleted after conversion; they are disconnected from shading engines and left in the scene.
- Attribute-transfer loops skip `normal_bump`, `displacementScale` and `displacementTexture`; specialized modules handle them.
- A displacement config `node_type: "displacementShader"` is a sentinel that connects the texture directly to the SG displacement slot rather than creating a node. Other displacement node types create real nodes.
- `node_type` values in JSON must exactly match Maya's case-sensitive node types.

## Builder and batch data flow

`MaterialBuilder.build()` wraps a single material construction in an undo chunk and `_build()`. Inputs are universal channel names mapped to texture paths plus `channel_options`. Normal/bump mode is derived from channel options (default normal); displacement is indicated by the presence of `displacementTexture`.

- `BuilderContext` owns naming lookup from `builder_naming.json`, node creation through `shadingNode` with `asShader`/`asTexture`/`asUtility`, connection helpers, layered texture construction and path cleanup.
- Material metadata loads the configured plugin when needed, creates the material node and `<material>SG`, resolves renderer surface/displacement slots and connects the configured material output attribute (default `outColor`) to the SG surface slot. Material-level prerequisites must succeed or the build aborts; per-channel `builder_prerequisites` are applied per channel and reported as issues on failure.
- Channel strategies are generic and configuration-driven:
  - Color channels use parameterized color-chain construction with `color_weight_pairs`; optional full pipeline adds color correction, layered texture and the configured ramp stops. Missing/invalid ramp stops or stop-write failure becomes a reported build issue.
  - Scalar channels use the scalar-chain builder. The `use_full_chain` option applies only to `specularRoughness`; metallic and opacity always connect directly.
  - A configured `metallic_model` is built through the shared metallic model without adding compensation nodes, and approximations are recorded as issues.
  - Normal/bump nodes come from `bumpNormal.json`, including configured `extra_nodes` file materialization. Displacement comes from the material `displacement` config, including sentinel direct connections and real displacement nodes.
  - Optional quick-select set creation and color weight folding follow config and caller flags.
- `last_build_issues` is cleared at the start of each build, so stale issues never leak into another material.

`BatchBuilder.build_material()` converts a scanner material dictionary into universal `input_paths` and `channel_options` and delegates to `MaterialBuilder`. `BatchBuilder.build_all()` runs inside a texture-statistics scope and one undo chunk (nested with per-material builder chunks), catches per-material exceptions into `BuildResult` objects, isolates failures, guards the progress callback and returns results plus a summary.

Texture scanning and editable batch state:

- `TextureScanner` reads `texture_channels.json`, applies session aliases and ignores, compiles sorted longest-first aliases into a shared `ChannelMatcher`, and parses channel markers, priorities, bit-depth/resolution tokens, ignored keywords, duplicate-channel conflicts and directory-shared alias tokens (an alias present in at least 60% of files in a directory with at least 3 files is treated as a set-wide suffix, with fallback to unfiltered parsing if nothing could be parsed).
- Recursive scans process each directory independently for common-token detection and merge results.
- `TextureScanModel` layers manual decisions (ignore/restore, candidate selection, channel assignment, material rename, undo edits) over an immutable `TextureScanResult`. It keeps stable candidate/group IDs, invalidates cached group state only for affected groups, and produces a frozen `BuildPlan` with adopted recommendations, missing-file skips, empty skips, conflict skips and mixed-resolution issues. Edits never rescan the directory; changing scan options or folders requires a new scan and discards edits only after confirmation.
- Filename matching lives in `core/texture/filename_match.py` and is shared by the scanner and the Colorspace name driver.

## Colorspace data flow

`core/colorspace/matcher.py` defines `ColorSpaceMatcher`, composed of:

- `NameDriver`: pure Python filename matching using the shared `ChannelMatcher` and `texture_channels.json`; matched channel `type` maps to an internal role (`color -> srgb`, other types -> raw), deduplicating same-role matches and retaining different-role ambiguity. It matches the stem without extension.
- `ChannelDriver`: breadth-first tracing of a `file` node's downstream connections with depth limit 4 and a 1000-node budget, skipping bookkeeping containers and texture-source types; matches normalized destination attribute names against `colorSpace.json` roles expanded with `config/material/*.json` attribute names. `TraceResult` carries `complete`, `truncated`, `depth_limited` and `errors`.
- `ColorSpaceResolver`: maps an internal role to the first configured alias actually present in Maya's available input color spaces; never silently falls back to another space.

`scan()` reloads the name driver from the shared loader, resets per-refresh caches, computes directory-level shared keywords across sibling file nodes and evaluates every `file` node read-only. Final states are `MATCHED`, `CONFLICT`, `AMBIGUOUS`, `UNMATCHED` and `INVALID`. Channel-only evidence from an incomplete trace is downgraded to `AMBIGUOUS`; complete filename evidence can still produce `MATCHED`. `apply_matched(..., revalidate=True)` re-evaluates candidates against the live scene before writing and reports changed suggestions as `stale` without applying them. Only `MATCHED` results are ever auto-applied, in a single undo chunk. Manual colorspace assignment uses actual Maya input spaces; the ignore-rules helper sets `ignoreColorSpaceFileRules` on all `file` nodes.

## Caches and state lifetimes

All scene queries stay fresh across independent operations because node renames, deletions and rewiring can invalidate cached node lists. Caches are short-lived or scoped explicitly:

| Owner | Cached state | Lifetime and invalidation |
|---|---|---|
| `ConfigLoader` | Parsed material/bump/CC/colorspace/texture configs, renderer registry and session-only overrides | Session object; created once per main window and injected into builder/tabs; overrides live only in memory |
| `BumpConverter` | Batch-scoped `file` node index (`_file_index`) | Reset at the start/end of `convert_all` and at the start of a standalone `convert`; new file nodes are added during the batch; never shared across operations; nested conversions log a stale-index warning |
| `CCConverter` | Batch source-conversion cache (`_converted`, `_generated_targets`) and per-material source entries/reported issues/transaction | Shared across one `convert_all`; `begin_material()` clears per-material state but preserves the batch source cache; `reset()`/`end_batch()` clears everything; failed targets are not cached; transaction rollback restores this material's rewired edges |
| `scene.texture_stats` | ContextVar dictionary of numeric means and channel counts keyed by `(path, srgb)` | Entered by `texture_stats_scope` for one `convert_all` or `build_all`; values are numbers only, never plugs or pixel buffers; files over 64 MiB, decoded images over 4096x4096 or unsupported PNG forms are rejected and not cached |
| `TextureScanModel` | Per-group `GroupState` cache, overlay decisions and undo stack | One scan session; edits invalidate only the affected group(s); a rescan creates a new model |
| `TextureScanner` / `ChannelMatcher` | Compiled alias table sorted longest-first | Per scanner instance; rebuilt when scanning with current config/session overrides |
| `filename_match` | Pure-function `lru_cache` for normalized stems and underscore regex patterns | Process lifetime; inputs are pure strings and config aliases, never Maya state |
| `ColorSpaceMatcher` / `ChannelDriver` / `ColorSpaceResolver` | Material-node lookup cache, shader-type cache and available OCIO colorspace set | Cleared by `reset()` on every scan/revalidation; name driver is rebuilt from the shared loader before a scan; resolver OCIO cache is not dropped by a name-driver rebuild |
| `ConfigValidator` | `_plugin_cache` of plugin load status | One `validate_all()` run; reset at the start |
| `Logger` | Bounded ring buffer of structured records, optional event ids/details and synchronous sink subscriptions | Process-wide singleton; bounded, eviction tracked separately; not a scene cache |
| `OperationSession` | Current operation's raw record list, structured event/diagnostic/network summaries, incremental report handle and completion snapshot | One explicit operation; nested starts share the session, finish/exception finalizes and releases it; never shared across operations |

No cross-operation long-term cache of Maya nodes, connections or graph topology is allowed.

## UI architecture

`MainWindow` creates one `ConfigLoader`, one `BuilderContext` and one `OperationGuard`-equipped set of six tabs. It injects the shared loader/context, populates target material combos from config, applies the dark QSS stylesheet, titles the window with `__version__`, and tracks the active Log tab.

| Tab | Main responsibilities |
|---|---|
| Converter | Refreshes convertible materials, selects a config-driven target, runs batch conversion with `OperationGuard`, reports progress every five materials and on the last item, and shows summary banners |
| Material Builder | Manual texture path entry for supported channels, config-driven target list, full-chain toggle, quick-select-set toggle, builds via `MaterialBuilder` and reports issues |
| Batch Builder | Directory scan options, Include Subfolders, Separate by Directory, Group Resolution Variants, standalone bit-depth tokens, session-only Custom Channel Names editor, editable table/actions/undo edits, conflict-skip option, Build Selected / Build All via `BatchBuilder` |
| Colorspace | Read-only Refresh table with match diagnostics, Apply Selected / Apply All Matched with revalidation, manual colorspace assignment, row selection sync and ignore-rules helper |
| Node Tools | Config-driven node-type selections, shading-engine renaming, `file` creation from `place2dTexture` with attribute and UV/filter transfer |
| Log | Config Validation controls, embedded global `LogViewer`, Open Log Folder and Clear Log (live log only); Config Validation also writes an operation report |

Operation state and safety:

- `OperationGuard` (Qt-free) implements `try_begin()` / `end()`; rejected re-entry logs a WARN and returns False. `end()` is called in a `finally` path and notifies the main window.
- `MainWindow._set_busy` disables the registered submission widgets across all six tabs while any operation is running, preventing a second submission from another tab during `processEvents()` repaints. Unlocking calls each tab's `restore_action_states()` (for example Converter restores Copy Report availability from its latest snapshot). All Maya scene commands remain on the main thread; batches do not introduce background scene threads.
- `ui/operation_report.py` is the UI adapter: after the guard accepts a submission it queries scene name/Maya version, starts an `OperationSession`, and finishes it on success, failure or exception; query/report/clipboard failures must never alter business results or mask original exceptions. Converter adds a split Copy Report button beside **Convert All Materials** (main button and menu Copy Report / Copy Full Report / Open Report / Open Log Folder); the snapshot lives in tab memory independent of disk files and live-log clearing, and stores body/full-text boundaries without parsing headings. The body is always copyable; full text is available only when capture completed, otherwise the related action is disabled and explained. Log's Open Log Folder opens the current scene log directory, while Clear Log clears only the shared live buffer and table.
- Batch progress callbacks in the UI call `processEvents()` only every five materials and always on the final material, balancing responsiveness against overhead.
- `ui/feedback.py` provides best-effort operation feedback: START/success banners, warning banners, error dialogs and `show_result_banner`. The severity order is failed > partial (wiring reached only some SGs) > with_issues > success. Logger failures fall back to the logger-independent stderr channel `report_terminal`; dialog/banner failures are logged and never alter business control flow; original exceptions are always re-raised.
- Core never imports UI; feedback wrappers exist only in the UI layer.

## Logging and error handling

`core/logger.py` implements a UI-agnostic `Logger` singleton:

- Structured levels: `ERROR`, `WARN`, `SKIP`, `INFO`, `DEBUG`, `OK`.
- `LogRecord` carries monotonic `seq`, timestamp, level, source, context, message, normalized `nodes` snapshot, and optional `event` and `details` dictionary. `Logger.add_sink()` / `remove_sink()` provide synchronous observers independent of the `drain()` cursor and bounded ring buffer; sink errors never affect the logging caller. Converter, Builder, colorspace and validator attach structured events to key records (preserving material, channel, reason code, parameter values, slots and nodes), and the report session aggregates diagnostics, network operations and business results as records arrive without parsing message text. `Logger.scope(source=..., **context)` is lexical: explicit source overrides the outer scope, empty source inherits, per-record `source=` overrides both, and context merges; both restore on exit.
- `core/reporting/` is the pure-Python reporting domain: `session.py` starts recording after an explicit operation is accepted by the guard, exclusively creates `logs/<scene stem>/YYYY-MM-DD_HH-MM-SS_<operation>[_<renderer>].md` and incrementally appends raw logs at every level. Non-DEBUG records flush immediately; DEBUG records flush only when at least 0.25 seconds have elapsed since the previous flush; on completion it flushes and closes the file, writes the body plus `Detailed Log` to a same-directory temporary file and atomically replaces the report; there is no background timer or thread. Nested starts share one session; retries are independent. Finalization failure or force-interruption preserves flushed records (unflushed DEBUG text may be lost); an exception finalized normally is recorded as an error and still produces a report. Write failures warn once without falling back to another directory; the structured body stays in memory, while full text is available only when record capture completed and unavailable full-copy actions are disabled and explained rather than treating a truncated file as complete. An active session retains all records of that operation in memory for the full report, unaffected by eviction from the 20,000-record `Logger` ring buffer, so memory grows with log volume. `sanitize.py` applies best-effort redaction to exported text (paths, current username, machine name) and sanitizes filename components without rewriting live logger records; `formatting.py` centralizes raw-log lines and Markdown table/node/code-fence escaping; `report.py` builds Overview, Summary, Issues & Failures, Material Results, Network Changes and Diagnostics from `ConversionResult`/`summarize_results()` and structured events (empty sections omitted), with detailed raw logs appended only in the full document. `build_full_report()` preserves body boundaries; `ReportSnapshot` stores body and full text separately.
- The buffer is a thread-safe bounded deque of `DEFAULT_MAX_RECORDS` (20,000) records. When full, an incoming ERROR/WARN evicts the oldest non-critical record when one exists (continuing from a scan cursor), otherwise the oldest record and increments `dropped_critical`; a non-critical record evicts the oldest record. `dropped` and `dropped_critical` expose eviction counts.
- UI consumes logs through the single-consumer `drain(after_seq)` API, which returns new records, evicted sequence numbers and a `reset` signal when the caller is more than one full buffer behind or eviction history is no longer available. `poll(after_seq)` is available for simple readers.
- `LogViewer` polls every 150 ms only while the Log tab is visible; hiding pauses polling, and showing drains immediately with reset/catch-up. `LogModel` uses the same 20,000 limit, removes evicted rows by sequence and supports level/source/text filters, presets, clear/copy and selecting nodes from a row.
- `nodes=` snapshots are cleaned and deduplicated at write time, plugs are converted to node names by callers, and at most `MAX_NODES` (50) names are kept with an overflow marker. UI context-menu selection reads `record.nodes`; it never parses message text.
- High-frequency connection loops (such as place2dTexture-to-file links) use `BuilderContext.connect(..., quiet=True)` so each successful connection is DEBUG-only and a single summarized DEBUG record with nodes is emitted after the loop; failures still log ERROR with nodes.

All `except` handlers must do something observable: log, re-raise, call `report_terminal`, or carry an explicit `# noqa: silent-fallback <reason>` marker restricted to cases where even stderr is unavailable (such as the terminal fallback itself). Core and UI code must not call `print()` or `cmds.warning()` directly; they use `get_logger()`. `scripts/check_no_silent_pass.py` enforces this structurally with AST analysis in CI. Default visible levels are ERROR/WARN/SKIP/INFO; attribute-level details use DEBUG.

## Extension model

### Add a material type

Create `config/material/<NodeType>.json` with a `material` block whose `renderer` is a registered, non-native renderer, along with attribute mappings and optional rules, prerequisites, displacement and `metallic_model`. No Python change is needed if the renderer's generic conversion capabilities and Builder channel strategies already cover the mappings. Run the pure config/schema tests, the Log tab configuration validation in Maya, and the mayapy suites for the affected renderer.

### Add a renderer

Within the existing generic capabilities, adding a renderer requires only configuration:

1. Register the renderer in `config/renderers.json` with its `short_name`, `alpha_is_luminance`, surface/displacement slots and `native_patterns` as needed.
2. Add at least one `config/material/*.json` with a matching `renderer`. Native groups may have no material config but cannot be material renderers.
3. Add bump/normal and CC sections/configs for the renderer when needed. Non-native renderer sections require a material config; CC files require `<node_type>.json` naming and valid schema/encoding/algorithm combinations; the CC directory is rejected atomically on validation failure.
4. Run configuration schema/loader tests and the Log tab validator in Maya with the renderer plugin available.

No core Python code changes are needed when the renderer uses existing attribute, CC, bump/normal, displacement, texture (`file` + `place2dTexture`), metallic-model and implemented Builder channel strategies. A new renderer is never added by hardcoding its name or attribute names in Python; consumers query the registry/config loader.

### Requires Python extension and tests

- New Builder channel strategies or new material properties beyond `color`, `float`, `roughness`, `normal_bump` and `displacement` require extending `core/builder/material_builder.py` and its tests. The current texture node creation is fixed to Maya `file` + `place2dTexture`; renderer-provided texture nodes are a documented future extension point, not implemented.
- New CC encodings, algorithms, derived-output rules or output-role semantics require extending the shared encoding table, schema/loader parsing, pure mapping/algorithms/parameters modules, the CC converter, their offline tests and the color-correction reference/verification docs.
- New config fields must be wired into a consumer and covered by schema/loader/validator logic and tests; unused fields are forbidden.
- New Maya-facing behavior must follow the Maya API and node invariants above and keep new transaction/rollback paths covered by pure and live tests.
- Any change to domain dependencies or cross-domain imports requires updating `tests/test_core_architecture.py` deliberately; test and verification workflows are documented in [TESTING.md](TESTING.md) ([简体中文](TESTING_zh.md)).
