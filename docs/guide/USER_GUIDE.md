# User Guide

**English** | [简体中文](USER_GUIDE_zh.md) · [Home](../../README.md)

This guide covers Material Builder & Converter v1.1.2: launching the window, the six interface tabs and the operations available in each. Related documents: [Installation, upgrade and manual uninstall](../INSTALL.md) · [Compatibility](COMPATIBILITY.md) · [Conversion reference](../reference/CONVERSION.md) · [Color Correction reference](../reference/COLOR_CORRECTION.md) · [Configuration reference](../reference/CONFIGURATION.md).

Open the tool from the `materialConvert` Shelf button, or start it manually as described in the [installation guide](../INSTALL.md). The main window title is `Material Builder & Converter v1.1.2`. A dark theme is applied and the tab strip contains, from left to right: **Converter**, **Material Builder**, **Batch Builder**, **Colorspace**, **Node Tools** and **Log**.

[Converter](#converter) · [Material Builder](#material-builder) · [Batch Builder](#batch-builder) · [Colorspace](#colorspace) · [Node Tools](#node-tools) · [Log](#log)

## Shared behavior across tabs

- **One operation at a time.** While a batch conversion, Material Builder build, Batch Builder scan/build, colorspace write, node tool action or configuration validation is running, operation controls on every tab are disabled. A second submission from another tab is rejected until the running operation finishes. Maya scene commands still run on Maya's main thread; progress bars repaint roughly every five materials and always on the last item.
- **Undo.** A batch conversion, a single Material Builder build, a Batch Builder batch, colorspace writes and the file-node rule toggle each run inside a Maya Undo chunk. One Ctrl+Z reverts that operation as a step. Conversion keeps old material, color-correction and intermediate nodes in the scene; only shading-engine wiring and converted links change.
- **Feedback and logging.** Every operation writes structured records to one shared logger. In-view result banners report failures first, then completed-with-issues, otherwise success (`failed > partial wiring > with issues > success`); partial wiring is a reserved diagnostic and normally appears as a rolled-back failure. Unexpected operation failures also show an error dialog. Warnings and errors can carry node references; see the **Log** tab.
- **Configuration-driven lists.** Material targets, node naming, bump/normal mappings, color-correction mappings, colorspace aliases and texture-channel rules come from JSON files under `config/`. Adding a configured material type updates the Material Builder and Batch Builder target lists automatically.
- **Automatic operation reports.** Every explicit operation (Converter conversion, Material Builder build, Batch Builder scan/build, Colorspace actions, Node Tools actions and configuration validation) saves a UTF-8 Markdown report after submission is accepted: `logs/<scene filename without extension>/YYYY-MM-DD_HH-MM-SS_<operation type>[_<renderer>].md`. Unsaved scenes use `Untitled`; same-named scenes share a directory, illegal filename characters are replaced, and same-second or concurrent operations use exclusive creation plus numeric suffixes. Opening the window or switching tabs creates no file. Raw logs at every level including DEBUG are appended in time order: non-DEBUG records flush immediately, while DEBUG records flush only when at least 0.25 seconds have elapsed since the previous flush; completion flushes and finalizes, with no background timer or thread. On completion the structured body is placed at the top and a `Detailed Log` code block at the end. When an exception is finalized normally the report still records it; if finalization fails or the process is force-interrupted, flushed records remain on disk (unflushed DEBUG text may be lost). Exported body, full text and text copied from the Log tab are sanitized best-effort (absolute paths redacted to a form that usually keeps the final name, current username and machine name replaced); the live log viewer itself is not rewritten. Report write failures warn once without interrupting the operation and the in-memory structured body remains copyable; the full text is available only when log capture completed and its unavailability is reported explicitly. History is user-managed with no automatic retention cleanup.

<a id="converter"></a>
## 1. Converter

![Converter tab](../images/convert_tab.webp)

The **Converter** tab converts existing scene materials into another material type through the universal PBR attribute mapping. Conversion is all-or-nothing per material for shading-engine wiring, and every degradation is reported as a warning or issue.

### Selection Source

- **Selected Objects** is a read-only summary of the current Maya selection: the first five node names, followed by `(+N more)` when there are more, or `(Nothing Selected)` when the selection is empty.
- **Refresh** queries the current Maya selection. Selected material nodes are used directly; when the selection contains no material, selected polygon shapes are traced through their shading engines' `surfaceShader` connections. Duplicate materials are removed. **Found Materials** lists each source material with its configured display name, for example `materialName (Arnold Standard Surface)`.
- If there is no selection, no material is found, or a query fails, a message is logged and the list reflects the result. Call **Refresh** again after changing the Maya selection. **Convert All Materials** snapshots the current list when clicked, so later selection changes do not alter the running batch.

### Conversion Settings

- **Target Engine/Shader** lists every material configured under `config/material/`, ordered by node type. The shipped configurations are:

| Renderer | Material node type | Display name in the UI | Converted material suffix |
|---|---|---|---|
| Arnold | `aiOpenPBRSurface` | Arnold OpenPBR Surface | `_aiPBR` |
| Arnold | `aiStandardSurface` | Arnold Standard Surface | `_aiStd` |
| Redshift | `RedshiftMaterial` | Redshift Material | `_rsStd` |
| Redshift | `RedshiftOpenPBRMaterial` | Redshift OpenPBR | `_rsPBR` |
| Redshift | `RedshiftStandardMaterial` | Redshift Standard Material | `_rsStdMat` |
| RenderMan | `PxrSurface` | RenderMan PxrSurface | `_pxrSurf` |
| V-Ray | `VRayMtl` | V-Ray | `_vray` |

- A converted material is named `<sourceMaterial>_<suffix>` using the suffix above; Maya may uniquify the name if it already exists. The target material is created and wired to the source material's shading engines. Old material nodes are never deleted—they are only disconnected from the shading engines.

### Convert All Materials

1. Put the source materials in **Found Materials** with **Refresh**, choose the target material type and click **Convert All Materials**. The tab does not provide a preview or a separate selected-only conversion command.
2. If the queue is empty the operation stops with an error; if no target is selected it also stops. Materials whose node type already equals the target type are skipped and logged as `SKIP` (`already ...`).
3. For each remaining material the converter identifies source and target configurations, creates the target material, applies target prerequisites, transfers attributes and handles bump/normal, color correction and displacement, then commits shading-engine wiring. Results are summarized in the log and in-view banner.
4. A progress bar shows converted/total during the batch. On completion the newly converted materials are selected in Maya, and the tab refreshes its material list from the current selection.

<a id="copy-report"></a>
### Copy Report

- A split drop-down button **Copy Report** sits next to **Convert All Materials**. It is disabled before the first conversion and during conversion; when a conversion finishes it stores an immutable report snapshot that is copyable even when every material failed. Changing the target, clearing the live log, switching scenes or running another operation does not alter the latest conversion snapshot; the next conversion replaces it.
- The main button and the **Copy Report** menu item copy the latest conversion's English Markdown body (excluding `Detailed Log`) to the clipboard by default; it matches the file body. On success the button briefly shows `Copied!` without a dialog; clipboard failure prompts and allows retry. Menu **Copy Full Report** copies the full text including the complete raw log (with DEBUG); **Open Report** opens the report in the system default program; **Open Log Folder** opens the report's folder. When writing failed, finalization failed or was incomplete, or the file was deleted, the body can still be copied from memory; the full text is available only when record capture completed, and when unavailable it prompts clearly instead of copying a truncated log; unavailable file actions are disabled or explained.
- The conversion body lists **Overview**, **Summary**, **Issues & Failures**, **Material Results**, **Network Changes** and **Diagnostics** in order, followed by **Detailed Log** in the file. Overview shows the result, time, Maya version, target renderer/material, scope and duration. Summary separates clean and with-issue successes, states the submitted-material denominator, percentages, success rate (n/a for empty batches) and source material type distribution. Issues & Failures prioritizes failures and warnings with cause, slots, parameter values, scene impact, rollback state and advice for known reason codes, distinguishing floating materials from SG commit failures. Material Results lists old/new names, source type, wired/total SG and status per material. Network Changes counts material creation, SG rewiring, bump/normal, displacement, inversion and color-correction operations, distinguishes create/replace/reuse/commit/rollback, deduplicates shared nodes and marks unconfirmed impact scope. Diagnostics aggregates repeated diagnostics; empty sections are omitted.

### Conversion results

| Result | Meaning |
|---|---|
| **Converted** | Target material was created, transfer completed and every source shading engine was rewired to it, with no reported issues. |
| **Converted with issues** | Conversion completed, but non-critical channel, CC, bump/normal, displacement, limitation or `alphaIsLuminance` issues were recorded as warnings. Review the log entries and check the rendered result. |
| **Failed / unwired** | The conversion or shading-engine commit failed. For `unwired`, the material was created but no shading engine took it, so the scene still renders the old material. If a later shade-engine connection failed after earlier ones were wired, all touched SG slots are rolled back and the log reports how many shading engines had been wired before rollback. |
| **Skipped** | The source type could not be identified or already equals the target type. Logged at `SKIP`. |

### Conversion behavior and warnings

- **Attribute mapping.** Universal attributes are mapped through source and target JSON configurations; Python does not hard-code renderer attribute names. Source channels stored as glossiness are inverted to roughness according to the source `material.invert` condition (for example `VRayMtl`'s `useRoughness` mode; if the switch cannot be read the converter warns and conservatively assumes inverted). Black color values without texture connections automatically zero their paired weight through `color_weight_pairs` in `config/material/common.json`. Non-finite floats (`NaN`/`Inf`) are refused and reported as issues; color/scalar mismatches broadcast or take the first channel; unsupported anisotropy sign loss and per-material `limitations` are reported as issues.
- **Bump/normal and displacement.** Bump and normal nodes are detected and converted using `config/bumpNormal.json`; normal-space semantics are preserved when the target exposes a space switch, and object-space normals on targets without one are reported as unsupported instead of silently downgraded. Displacement is converted per shading engine and reuses one target displacement node for shading engines that share the same source displacement. Renderer-specific shading-engine slots and fallback to standard slots come from `config/renderers.json` and material configurations.
- **Transactional shading-engine commit.** Before rewiring, the converter snapshots surface and displacement slots for every source shading engine. If the snapshot cannot be read, or a target slot is connected to an unrelated node, conversion aborts before changing anything and reports `unwired`. If a connection fails during commit, only the `(shading engine, slot)` pairs actually touched are restored and the material is reported as failed; a half-wired scene is never presented as success.
- **Foreign native nodes and unmapped values.** Upstream nodes matching another renderer's native pattern produce a WARN issue that they may not evaluate in the target renderer; the network is not rewired. Non-neutral source values with no target mapping produce an `no target mapping; source value omitted` issue instead of disappearing silently.
- **Color correction and the save warning.** All color-correction details are in the [Color Correction reference](../reference/COLOR_CORRECTION.md).

> **Save the scene before converting.** Cross-renderer conversion replaces upstream color-correction (CC) nodes in place, including intermediate and serial CC chains at any depth. It transfers the connected input or constant RGB (verified by readback), redirects every downstream signal plug to the replacement—including the source material, unselected materials that share the same CC, intermediate nodes and exact outputs such as component or alpha plugs—disconnects the replaced old links, and keeps the old CC node and intermediate nodes in place. No clones or CC compensation nodes are created. Same-renderer conversion reuses the existing CC chain without rewriting the network. A source CC shared across a batch is converted once and reused; each material has its own CC edge transaction, so a failed material rolls back its CC rewiring and reports any rollback failure while earlier successful materials stay converted. CC parameter writes keep the existing mode, encoding, guard and readback rules and report WARN issues when a value cannot be represented.

- **CC output roles and missing target configurations.** A target CC must provide the output role used by the source output. If the target configuration lacks a required role, conversion fails critically with `output_role_missing`, rolls back that material's CC edges and does not commit new shading-engine wiring. If the target renderer has no CC configuration at all, a direct connected CC with an upstream input is bypassed with WARN issue `target_cc_missing`; a direct CC with only a constant input fails critically with `bypass_input_missing`; indirect or serial CC chains are reported as unsupported and left untouched.
- **Configured metalness approximation.** A material configuration may declare a `metallic_model` for a material with no direct metalness input (the shipped configuration declares it for `PxrSurface`). The converter then approximates metalness jointly with `baseColor` and `baseColorWeight` from constants or verified single-channel grayscale PNG statistics, and uses the same model for reverse inference. No helper, arithmetic, pre-conversion or metalness compensation nodes are created, and source `file` nodes or shared upstream attributes are never edited. Every approximation, loss, adopted input and rejected or ambiguous reverse inference is reported as a WARN issue; the approximation is not exact metalness and requires visual review. Exact conditions are in the [Conversion reference](../reference/CONVERSION.md).
- **Alpha Is Luminance.** After conversion succeeds, including all required shading-engine wiring, the converter may enable `alphaIsLuminance` on upstream `file` nodes that feed the target through `outAlpha` (the `opacity` channel is exempt). The target renderer's `alpha_is_luminance` setting in `config/renderers.json` controls this (default true; shipped configurations with it disabled skip the scan with a DEBUG log). Newly enabled nodes log INFO, already-enabled nodes DEBUG, and write failures become non-critical WARN issues. Changing a shared `file` node can affect other materials using its alpha; a cross-renderer conversion from a material with a configured `metallic_model` skips the fix so shared source textures are not modified.

<a id="material-builder"></a>
## 2. Material Builder

![Material Builder tab](../images/materialBuilder_tab.webp)

**Material Builder** builds a complete PBR material network from texture paths for a configured target material type.

### Controls

- **Name** is the base material name; its default is `Material` (from `config/builder_naming.json`).
- Channel rows are grouped and each row has a checkbox, a path field and a `...` button that opens an image file dialog (`*.png *.jpg *.jpeg *.exr *.tif *.tiff *.tx *.hdr` or all files):

| Group | Channel control | Universal attribute | Default state / option |
|---|---|---|---|
| Color Channels | **Color:** | `baseColor` | Checked |
| Color Channels | **SSS:** | `subsurfaceColor` | Unchecked |
| Color Channels | **Emission:** | `emissionColor` | Unchecked |
| Color Channels | **Transmission:** | `transmissionColor` | Unchecked |
| Color Channels | **Reflection:** | `specularColor` | Unchecked |
| Color Channels | **Sheen:** | `fuzzColor` | Unchecked |
| Scalar Channels | **Roughness:** | `specularRoughness` | Checked; option **Glossiness (Invert)** unchecked |
| Scalar Channels | **Metallic:** | `metallic` | Unchecked |
| Scalar Channels | **Opacity:** | `opacity` | Unchecked |
| Geometry Channels | **Normal/Bump:** | `normal_bump` | Checked; option **Normal (Uncheck for Bump)** checked |
| Geometry Channels | **Displacement:** | `displacementTexture` | Unchecked |

- Unchecking a row excludes that channel from the build. A checked row with an empty path still builds its channel chain with unassigned texture nodes (the field placeholder notes this).
- **Add To Quick Select Set** is checked by default and creates a quick select set named `QS_<material node name>` containing the nodes created by the build. **Use Full Builder Pipeline** is checked by default; see below for which channels it affects.
- The material type dropdown is populated from `config/material/` in the same way as the Converter tab. Click **BUILD** to build the material. The button, target list, name and option controls are disabled while an operation is running.

### Build behavior

- The material plug-in declared by the configuration is loaded if it is not already loaded; a failure stops the build with an error dialog.
- Naming and prefixes/suffixes come from `config/builder_naming.json` (material `M_`, `place2dTexture` `p2d_`, `file` `tex_`, layered texture `lyr_`, ramp `ramp_`, color correction `cc_`, bump/normal/display helpers, and channel suffixes such as `_color`, `_rough`, `_sss`, `_nrm`, `_disp`…). Maya may uniquify a conflicting material name. The builder creates the material and its `<material>SG` shading engine, connects the configured material output attribute (default `outColor`) to the renderer's surface slot when it exists on the SG (falling back to standard `surfaceShader` with a WARN), and connects displacement to the renderer's displacement slot similarly.
- Material-level prerequisites are applied before channels; a failure aborts the build. Channel-specific builder prerequisites are also applied where declared (for example enabling a renderer's SSS mode for a built SSS channel) and failures are recorded as build issues.
- **Full pipeline vs direct connection.**
  - **Color channels** (Color, SSS, Emission, Transmission, Reflection, Sheen): when a target CC configuration exists and **Use Full Builder Pipeline** is on, the chain is `file -> target default CC -> layeredTexture -> material attribute`. With the pipeline off, or when the target renderer has no CC configuration, the file connects directly to the material attribute. When the material maps a weight attribute for that channel, it is set to 1 after connection.
  - **Roughness**: feeds `file.outAlpha`, always has `alphaIsLuminance` enabled, and is the only scalar channel affected by **Use Full Builder Pipeline**. With the pipeline on it goes through a Maya `ramp` (`file.outAlpha -> ramp.vCoord -> material attribute`), with stops written from `builder_naming.json` `ramp_stops` (shipped default black to white; invalid or failed stops become build issues). With the pipeline off it connects directly. **Glossiness (Invert)** marks the roughness input as glossiness and passes the inversion option (set on the file node where the `invert` attribute exists).
  - **Metallic and Opacity** always connect directly and do not use the full chain. Opacity may be a color attribute on some materials; scalar connection falls back to `outColor` when needed.
  - **Normal/Bump**: **Normal (Uncheck for Bump)** chooses normal mode when checked and bump mode when unchecked. The chain and default scale come from `config/bumpNormal.json`; a mapping can be a standalone node or a material attribute, and the texture connection source comes from `file_source` (the shipped configuration uses `outAlpha` for bump and `outColor` for normal). The Builder builds tangent-space normal maps (it has no normal-space switch).
  - **Displacement**: uses the material's displacement configuration (`file -> displacementShader` or the renderer's real displacement node). With the pipeline on, the texture passes through a `layeredTexture` first; with it off, the file connects directly to the displacement node's mapped input. The displacement node connects to the SG displacement slot (dedicated slot when present, otherwise the standard slot).
- **Metalness approximation.** If the material configuration declares a `metallic_model` (the shipped configuration declares it for `PxrSurface`), the metallic input is handled by that model instead of a direct scalar chain. A missing metallic input defaults to `m = 0`; a metallic texture drives the model through `outColorR`; base color and metallic are processed together. Every approximation, unconsumed texture and model issue is recorded in the build result as a WARN issue. No extra compensation nodes are created and source files/shared attributes are not edited.
- **Issues and failures.** Missing target mappings, missing bump/normal or displacement configurations, missing builder prerequisites, invalid ramp stops and unsupported inputs are logged as SKIP/WARN and recorded as build issues instead of being silently skipped. A build that finishes with issues shows a warning banner and WARN log entry; a build that cannot create the material or load the plug-in shows an error dialog and logs the failure. The created material is selected on success. A single Material Builder build is one Undo step.

<a id="batch-builder"></a>
## 3. Batch Builder

![Batch Builder tab](../images/batchBuilder_tab.webp)

**Batch Builder** scans a texture directory by filename, groups textures into materials, lets you review and edit decisions, and builds the materials with Material Builder's channel chains.

### Layout and options

- **Texture Directory**: path field, **Browse...**, **Scan Directory**, and three checkboxes (all unchecked by default): **Include Subfolders**, **Separate by Directory**, **Group Resolution Variants**.
- **Build Options**: **Target Material** list, **Use Full Builder Pipeline** (checked), **Add To Quick Select Set** (checked), **Skip Materials With Conflicts** (unchecked).
- **Custom Channel Names**: collapsed by default; see **Custom Channel Names** below.
- A stale-preview notice, **Build All** and **Build Selected** buttons, the progress bar, the **Texture / Material List** table and filters, and the **Materials to Build** summary list.

### Scanning rules

- Choose an existing directory and click **Scan Directory**. If the directory is invalid a warning is logged and nothing is scanned. The scanner reads filenames only; it does not read image metadata or pixels. Supported extensions and ignore keywords come from `config/texture_channels.json` (shipped extensions: `.png`, `.jpg`, `.jpeg`, `.exr`, `.tif`, `.tiff`, `.tx`, `.hdr`). Files with other extensions are ignored. Files whose normalized name tokens match an ignore keyword (for example `preview`, `thumb`, `demo`, `render`, `swatch`, `teaser`, `gross`, `hires`, `flat`, `clay`, `sphere`, `cube`, `donut`, `icon`, `logo`) are skipped entirely and are not reported as unparsed; `page` is deliberately not an ignore keyword.
- **Filename matching** is shared with the Colorspace tab: `-`, spaces and parentheses act as separators; aliases are tried longest first. Matching rules are: exact token equality (`_col` matches `col`); alias with a glued numeric suffix (`d100 -> d`, `nrm16 -> nrm`, `rough4k -> rough`); aliases of four or more characters may match across underscores when bounded by non-alphanumeric characters (`met_allic -> metallic`); aliases of three or fewer characters match complete tokens only (`school` never matches `col`). Every matched channel marker is removed from the file stem to form the material name; the remaining name is cleaned to underscores and an empty result becomes `Material`. A file with several markers (`..._s050-g025`) has all recognized markers removed so it stays in the same material set.
- **Set-wide suffix detection.** Within each scanned directory, an alias token found in at least 60% of the texture files and in at least three files is treated as a property of the whole set, not as channel evidence for one file, and is also stripped from the material name. If ignoring those shared tokens leaves no file in that directory with a resolvable channel, that directory falls back to parsing without the automatic shared-token filter; manual **Ignore** entries always stay active. **Include Subfolders** scans each directory independently (so the shared-token decision is per directory) and then merges results.
- **Grouping options.** By default same-named materials merge across directories. **Separate by Directory** keeps groups from different directories distinct and gives duplicate names editable directory-based names (a shortest unique trailing directory prefix; collisions get numeric suffixes). **Group Resolution Variants** removes recognized filename resolution markers such as `_2K` or `2K` from the grouping name so files such as `rock_BaseColor_2K` and `rock_BaseColor_4K` join one material; with it unchecked they remain separate. Candidate file paths and filenames are never changed.
- **Candidate quality and conflicts.** Filename markers rank candidates for the same channel: declared bit depth, then declared resolution, then channel priority, then stable filename order. Bit depth is recognized from a glued alias (`nrm16`, `disp16`), explicit `16bit` or `16 bit`, and bare numeric tokens only when listed under **Standalone bit-depth tokens** (accepted values are 8, 16 and 32); asset numbers such as `004` or `45` are never quality evidence and an undeclared `_16` stays in the material name. Resolution markers are tokens such as `2k` or `4k`. Channel priorities in the shipped config let **Roughness** beat **Glossiness** and **Normal** beat **Bump** when both map to the same material attribute. Ties keep the earlier filename in stable order. A duplicated channel keeps one **Recommended** file and shows every other file as an **Alternative**; all candidates remain visible in the table.

### Table, filters and decisions

- The **Texture / Material List** table has columns **Material**, **Channel**, **File** and **Decision**. Click headers to sort; multiple rows can be selected. Tooltips show the material's build name, channel details (invert, normal/bump mode, original matched alias, filename bit depth/resolution), the full file path, and the recommendation reason (bit depth, resolution, channel priority or deterministic filename order).
- Decision values include **Auto** (only candidate for the channel), **Recommended** (unresolved channel's automatic pick), **Alternative** (other candidate or unselected alternative), **Selected** (confirmed with **Use This Texture**), **Ignored**, **Unparsed** (filename matched no channel) and **Missing File** (a chosen path no longer exists when building). Row colors distinguish recommended/kept conflicts, alternatives/dropped conflicts, unparsed files, ignored files and missing files.
- Filter buttons show **All**, **Unresolved N**, **Unparsed N** and **Edited N**. **Unresolved** counts channels with more than one candidate and no confirmed choice; **Unparsed** counts unparsed files that are not ignored; **Edited** counts rows affected by manual decisions. The search box filters on material, build name, channel, file path, filename and decision. The summary reports groups, unresolved channels and unparsed files. Filters and search only change which rows are shown; they do not change decisions or restrict **Build All** / **Apply** behavior.

### Editing actions

All edit actions below affect only the current scan. They are recorded in the scan model, not in Maya undo history.

- **Use This Texture** confirms the selected row as the channel choice. Exactly one non-ignored parsed candidate row must be selected. Choosing a **Glossiness** candidate carries its invert option, and choosing a **Normal** or **Bump** candidate carries that mode; switching to **Roughness** or the other geometry mode clears the respective option. A confirmed choice resolves the channel even when other candidates exist.
- **Assign Channel…** moves one selected non-ignored file to an existing material group or **(New Group)** and to one of the configured channels. Assigning a file to a channel applies that channel's options (for example invert for Glossiness or mode for Normal/Bump). Assigning an unparsed file gives it a channel; it can then be used. Moving a file to a new or different channel group can clear an existing confirmation for the target channel, leaving duplicate candidates unresolved until confirmed again.
- **Ignore** removes selected files from consideration and from the build; an ignored file's explicit confirmation is cleared. **Restore** returns ignored files to the candidate pool.
- **Reset Channel** clears confirmed selections for the selected parsed rows back to automatic recommendations; a channel with multiple candidates becomes unresolved again.
- **Rename Material** renames one selected material group's build name. The name must be non-empty and cannot duplicate another material group's name (case-insensitive), so materials cannot be merged by rename.
- **Open File Location** opens the operating system folder of the selected file row. If the file no longer exists, an error is logged and a warning banner is shown.
- **Undo Edit** reverts the latest manual edit in this scan model, multiple levels deep; it is not Maya's scene Undo and has no redo command.
- The table right-click menu offers **Use This Texture**, **Assign Channel…**, **Ignore**, **Restore**, **Reset Channel**, **Rename Material** and **Open File Location**.

Changing the directory, the scan checkboxes or the **Custom Channel Names** text marks an existing preview stale: the notice shows `Preview is stale - rescan to refresh.` and **Build All** / **Build Selected** are disabled until you rescan. Rescanning when the current preview has edits asks for confirmation with **Cancel** as default; **Discard Edits** discards the edits and rescans. **Clear** in Custom Channel Names resets the panel and shared session overrides and also marks the preview stale.

### Custom Channel Names

**Custom Channel Names** is collapsed by default below **Build Options**. Expanding it shows a hint line, an `Ignore =` field, a **Standalone bit-depth tokens** field, three side-by-side editors grouped by channel type—**Color** (`BaseColor`, `Transmission`, `Reflection`, `SheenColor`, `TranslucencyColor`, `ScatteringColor`, `Emission` in the shipped config), **Scalar** (`Roughness`, `Glossiness`, `Metallic`, `Opacity`) and **Geometry** (`Normal`, `Bump`, `Displacement`)—and a **Clear** button. The channel list is built from `config/texture_channels.json` and is therefore configuration-driven.

Syntax:

| Line | Meaning |
|---|---|
| `BaseColor = d, skin` | Use only these words for this channel in this session, replacing the alias list from `texture_channels.json` |
| `BaseColor =` (empty) | Keep the aliases from `texture_channels.json` |
| `Ignore = g, metalness` | These tokens are never read as a channel marker and are stripped from the material name |
| `# ...` | Comment, whole line or trailing |

- Channel names are case-insensitive (`basecolor` equals `BaseColor`). Words are comma-separated; surrounding spaces, empty entries and trailing commas are ignored. Tokens are normalized by lowercasing and removing hyphens and spaces, and use the same matching rules as the configured aliases.
- Unknown channel keys are reported in the status line (`unknown channel: ...`) and do not create a channel. The status line also summarizes overrides and the ignore count, or `all channels follow texture_channels.json` when no overrides are set. Overrides are session-only and are never written to disk.
- Overrides are applied when you click **Scan Directory** (the scanner is rebuilt). **Clear** immediately resets the panel and the shared session overrides. The **Colorspace** tab reads the same overrides through the shared `ConfigLoader` and refreshes its name driver before matching, so both tabs agree after an applied scan or clear.
- **Standalone bit-depth tokens** accepts digits separated by commas or spaces; only 8, 16 and 32 are used. A declared value treats a bare token such as `_16` as a bit-depth marker for quality ranking and removes it from the grouping name. Glued tokens (`nrm16`) and explicit `16bit` are recognized without this field.

**Matching rules** (identical to configured aliases):

1. **Token equality**: `_d` matches `d`.
2. **Word plus glued number**: `d100 -> d`, `s050 -> s`, `b005 -> b`, `nrm16 -> nrm`, `rough4k -> rough`.
3. **Long words (four or more characters) across underscores**: `met_allic -> metallic`.
4. Short words (three or fewer characters) match complete tokens only, so `school` never matches `col`.

**Every "letter + number" token needs a home.** Every token such as `d100`, `s050`, `g025`, `b005`, `r100` or `p050` must land in a channel line or in `Ignore`. The one you leave out stays in the material name and can split the texture set into separate materials. For example (`-` is a separator, so `s050-g025` is two tokens):

```text
concrete-45_d100.jpg        -> BaseColor
concrete-45_b010.jpg        -> Bump
concrete-45_s050-g025.jpg   -> both s050 and g025 need handling
```

| Panel line | Material name for `concrete-45_s050-g025.jpg` |
|---|---|
| `Glossiness = s` | `concrete_45_g025` — leftover |
| `Glossiness = g` | `concrete_45_s050` — leftover |
| `Glossiness = s, g` | `concrete_45` — correct |
| `Glossiness = s` plus `Ignore = g` | `concrete_45` — correct |

**Why single letters are user-supplied.** Single letters such as `d`, `b`, `s` and `g` have no built-in table because their meaning differs between libraries (`_r` can be reflection in one library and roughness in another), and libraries use different suffix shapes (`_top`, `_front`, `(g000)`). Written in the panel they are ordinary aliases:

- Matched anywhere in the name, so `concrete-52_b005_top.jpg` and `concrete-05_s100-(g000).jpg` also work.
- There is no built-in false-positive guard: `g1.png` or a stray `_g` in a hash name will be read as a channel unless you add it to **Ignore** (`Ignore = g` matches `g` and glued forms such as `g025`).

**Relation to the automatic rule:** outside the panel, the scanner automatically treats an alias token shared by most files of a set (at least 60% of at least three files, such as a `_METALNESS` suffix) as a set-wide suffix and strips it from the material name. **Ignore** is the manual counterpart and takes precedence; when automatic ignoring would leave no filename resolvable, the directory falls back to parsing without the automatic filter while keeping manual entries.

### Materials to Build and building

- **Materials to Build** reports how many materials will be created and why some are omitted. Each entry shows the build name, channel count, unresolved channels that will use their recommendation, invert/mode notes, and a mixed-resolution warning when chosen channels declare different resolutions. Empty groups (all candidates ignored or no channels) are omitted.
- **Skip Materials With Conflicts** skips groups that still have any unresolved channel; it does not change the scan and updates the **Materials to Build** list when toggled. Unresolved channels are otherwise built using their recommendations automatically, and the log and success banner report how many recommended textures were adopted.
- **Build All** builds every group in the current plan; **Build Selected** builds only groups that have a selected row in the table. Before building, the plan checks chosen files: a missing chosen file marks the affected rows **Missing File** and skips only the affected material—it never substitutes another candidate. Unresolved conflicts when skipping is off adopt recommendations; groups skipped for conflicts, missing files or empty channels are logged with counts.
- Building uses the same **Target Material**, **Use Full Builder Pipeline** and **Add To Quick Select Set** settings as Material Builder, with the same supported channels and issue reporting. A progress bar tracks the batch; the batch runs in one Maya Undo chunk and one failed material does not stop the rest. Completion logs summary counts and issues; the in-view banner reports failed first, then with-issues, otherwise the built count (and recommended adoption count). Mixed-resolution channels in a material are logged as WARN without blocking the build.

<a id="colorspace"></a>
## 4. Colorspace

![Colorspace tab](../images/colorSpace_tab.webp)

The **Colorspace** tab is the single UI entry point for assigning and matching texture colorspaces on scene `file` nodes. Node Tools does not provide colorspace operations.

### Scene File Nodes table

- **Refresh** scans every `file` node in the scene and evaluates automatic matching without modifying the scene. The table has columns **File Node**, **File Path**, **Colorspace** (current value), **Prematch Colorspace** (suggested value) and **Diagnostic** (the match state plus explanation; for example `CONFLICT: filename -> srgb, channel -> raw`).
- Non-`MATCHED` rows are highlighted. The **Diagnostic** column sorts by problem severity—`CONFLICT`, `AMBIGUOUS`, `INVALID`, `UNMATCHED`, `MATCHED`—not alphabetically. If the channel evidence is incomplete, the diagnostic appends `[channel evidence incomplete]`.
- The status line summarizes counts by state in severity order. The table caps displayed rows at 5000 and notes when it shows only the first rows; **Apply All Matched** still evaluates every match from the full scan.
- Selecting rows syncs Maya's selection to the corresponding `file` node(s) (`replace`); clearing the row selection clears Maya selection. Clicking Refresh does not change the Maya selection.

### Automatic matching

Two independent drivers evaluate each file node:

- **Name Driver** matches the file basename stem with the same `ChannelMatcher` rules and aliases used by Batch Builder, including any session **Custom Channel Names** overrides. A matched channel's configured `type` maps to a colorspace role: `color` channels map to `srgb`, all other types map to `raw`. Multiple distinct roles produce `AMBIGUOUS`; no alias produces no match. An alias token shared by most sibling files in the same directory (at least 60% of at least three files) is ignored as a set-wide suffix so it is not treated as evidence for one file; automatic shared tokens are restored only when no filename in that directory resolves without them, while manual **Ignore** tokens always apply.
- **Channel Driver** breadth-first traces all downstream connections of the file node (depth limit 4, node budget 1000; skips `file`/`place2dTexture` and Maya bookkeeping containers) and matches material shader target attribute names against `commonAttributeRoles` in `config/colorSpace.json` plus keywords expanded from `material/*.json`. One role matches; multiple roles are `AMBIGUOUS`. If the trace is truncated by depth or node budget or has read errors, its evidence is marked incomplete.

The combined state is:

| State | Meaning |
|---|---|
| `MATCHED` | Both drivers agree or only one driver matches; the role resolves to an available Maya input colorspace and can be applied. A complete filename match can remain `MATCHED` even when channel evidence is incomplete, with the diagnostic suffix noted. |
| `CONFLICT` | Filename and channel drivers both match but disagree on the role. |
| `AMBIGUOUS` | Either driver reports multiple roles, or a channel-only match rests on incomplete evidence (manual confirmation required). |
| `UNMATCHED` | Neither driver found a role. |
| `INVALID` | A matched role could not be resolved to any alias currently available in Maya's input colorspaces; read failures may also appear in the diagnostic. |

`colorSpace.json` maps each role to ordered Maya colorspace aliases. Resolution checks the actual colorspaces reported by Maya's color management and picks the first available alias; it never falls back silently to another colorspace. A role with no available alias is `INVALID`.

### Applying and manual assignment

- **Apply Selected** applies only `MATCHED` results among selected rows; other states are skipped. **Apply All Matched** applies every `MATCHED` result from the full scan. Before writing, each row is re-matched against the live scene, sibling filenames, current session aliases/ignores and available colorspaces; if a row's state or suggested colorspace changed, it is counted as `stale`, logged with a WARN and node reference, and not written. Writes set `file.colorSpace` in one Undo chunk, and the Colorspace column updates in place; click **Refresh** to recompute all diagnostics. Non-`MATCHED` states are never auto-applied.
- **Manual Colorspace Assignment** lets you choose any colorspace reported by Maya in the combo box and click **Apply to Selected File Nodes**. It applies only to selected rows in one Undo chunk, does not change matcher rules or configuration, and logs applied/failed counts. Requires a non-empty selection and colorspace.
- **Set ignoreColorSpaceFileRules on All File Nodes** sets `ignoreColorSpaceFileRules` to 1 on every scene `file` node in one Undo chunk, selects all file nodes, and logs applied/failed counts. It warns if there are no file nodes.

<a id="node-tools"></a>
## 5. Node Tools

![Node Tools tab](../images/nodeTools_tab.webp)

**Node Tools** contains batch selection shortcuts and two small scene utilities. Colorspace management is only in the Colorspace tab.

### Select Nodes

- **Select All Materials (Exclude Default)** selects every material node found through Maya's shader node types, excluding the default materials `lambert1`, `standardSurface1` and `particleCloud1`.
- **Select All File Nodes** selects all `file` nodes.
- **Select All Bump / Normal Nodes** selects all nodes whose types are configured in `bumpNormal.json` across the configured sections.
- **Select All LayeredTexture** selects all `layeredTexture` nodes.
- **Select All Color Correction Nodes** selects all nodes whose types are configured under `config/colorCorrection/`.
- Each button logs the selected count or a warning when nothing is found. Selection replaces the current Maya selection.

### Shader Group Operations

- **Rename Selected SG** finds shading engines connected to selected material nodes and renames each to `<materialName>SG`. **Rename All SG (Exclude Default)** does the same for all non-default materials in the scene. If the target name already exists for a different shading engine, a name conflict is logged and that shading engine is skipped; if it already has the target name, it is left as is. Failures are logged as warnings.
- These actions can rename shading engines for materials beyond the configured PBR types when you select them; they do not alter material networks.

### Texture Tools

- **Create File From P2D** requires the first selected node to be a `place2dTexture`. It creates a color-managed `file` texture node, copies the 2D transform attributes (coverage, translate frame, rotate frame, mirror U/V, stagger, wrap U/V, repeat UV, offset, rotate UV, noise UV) and connects the UV/filter outputs (`outUV -> uvCoord`, `outUvFilterSize -> uvFilterSize`). The new file node is selected and the creation is logged with node references. If the selection is not a `place2dTexture`, a warning is shown; connection failures are logged as errors.

<a id="log"></a>
## 6. Log

![Log tab](../images/log_tab.webp)

**Log** combines a global structured log viewer with configuration validation. Opening the tab or viewing entries does not change the Maya selection.

### Config Validation

- The **Config Validation** group explains that JSON attribute spelling is checked against actual Maya node types and that renderers without an installed plug-in are skipped automatically. Click **Validate All JSON Configs** to run it; the button is disabled while validation runs and the operation guard blocks other tabs' operations.
- Validation first runs offline structure and cross-reference checks for every JSON configuration, including the renderer registry, duplicate node types, schema fields and dangling references. It then creates temporary named nodes to check material node types and mapped attributes, prerequisites, invert switches, displacement mappings, metallic-model attributes, bump/normal mappings and extra nodes, and color-correction input, output, output roles, mask, mode conditions, parameter attributes and hard ranges where the plug-in is available. Temporary validation nodes are deleted at the end.
- A renderer plug-in that is not loaded is loaded when possible; if it cannot be loaded, that whole item group is marked `SKIP` and skipped—missing renderers are not reported as spelling errors. Empty mappings and common placeholders are also SKIP, not errors.
- The **Last run** label and the log show OK, ERROR, WARN, SKIP, INFO and total counts. The log viewer automatically switches to the **Validation** preset (`ConfigValidator` source) when a run completes. SKIP items are also explained as non-errors.

### Log viewer

- **Filter** level checkboxes: Error, Warn, Skip and Info are checked by default; Ok and Debug are unchecked by default. Colors distinguish levels; ERROR, WARN and OK rows are bold.
- **View** presets: **All** shows every level and source; **Validation** shows Error/Warn/Skip/Info from `ConfigValidator`; **Errors Only** shows Error and Warn from all sources. Changing the preset updates checkboxes and source selection; text search remains as entered.
- **Text** filters case-insensitively across message text, source and context values. **Source** filters to one recorded source (All Sources resets it). **Auto scroll** scrolls to the bottom when new records arrive while checked. **Clear Log** clears only the shared live logger buffer and the viewer; it never deletes history reports on disk. **Copy** copies all currently visible filtered rows to the clipboard as sanitized `timestamp [LEVEL] source context message` text. **Open Log Folder** opens the current scene's log directory, creating it on demand when missing.
- The table shows Time, Level, Source, Context (`key=value`) and Message. Tooltips contain the full date/time, level, source, context and node list. The status line shows `visible/total shown`, dropped record counts and critical count when records were evicted from the bounded buffer (buffer capacity 20000 records, matching the UI model), and the buffer capacity. **Memory and history boundary:** the live `Logger` buffer and `LogModel` keep the 20,000-record limit; an active operation report session separately retains all records of that operation in memory to build `Detailed Log` and `Copy Full Report`, unaffected by ring-buffer eviction (very large operations therefore use memory proportional to their log volume). The latest Converter report snapshot keeps its body and full text after completion; older history exists only on disk.
- Polling runs every 150 ms while the Log tab is visible; while the tab is hidden logging continues into the bounded buffer but the table pauses, and switching back catches up (or replaces the model with a snapshot if more than a full buffer behind).
- Right-click any log row that carries node references to show **Select Node: <name>** (or **Select N Node(s)** for several) and select those nodes in Maya. Log rows without node references have no context action. Node references are a snapshot from the time of logging and are not checked for existence before selecting.

## Related documentation

- [Installation, upgrade and manual uninstall](../INSTALL.md)
- [Compatibility](COMPATIBILITY.md)
- [Conversion reference](../reference/CONVERSION.md)
- [Color Correction reference](../reference/COLOR_CORRECTION.md)
- [Configuration reference](../reference/CONFIGURATION.md)
- [Material verification report](../verification/MATERIALS.md)
- [Color correction verification report](../verification/COLOR_CORRECTION.md)
- [Architecture](../development/ARCHITECTURE.md)
- [Testing](../development/TESTING.md)
- [Changelog](../CHANGELOG.md)
