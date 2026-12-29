# Installation, upgrade and manual uninstall

**English** | [简体中文](INSTALL_zh.md) · [Home](../README.md)

materialConvert v1.1.2 is a standalone Maya tool package for Maya 2024 or newer on Windows, using the PySide bundled with Maya. The release archive is `materialConvert_v1.1.2.zip` with one top-level `materialConvert/` folder, accompanied by a `materialConvert_v1.1.2.zip.sha256` sidecar. There is no separate uninstaller.

## Requirements and limits

- **Supported:** Maya 2024 or newer on Windows, using the PySide bundled with Maya. The installer requires the Maya graphical interface with a Shelf bar.
- The tool has no external runtime dependencies and uses `maya.cmds` only.
- Converting or building materials requires the matching renderer plug-in to be installed and loadable (Arnold, Redshift, RenderMan or V-Ray). The shipped material types and version limits are listed in [Compatibility](guide/COMPATIBILITY.md); `PxrSurface` requires RenderMan for Maya 28.0 on Maya 2027.
- There is no standalone uninstaller. Follow the manual uninstall steps below.

## Package contents

The extracted `materialConvert/` folder contains:

- `install.py`: the standalone drag-and-drop installer.
- `main.py` and `material_convert/`: the Material Builder & Converter application.
- `config/`: renderer, material, color-correction, colorspace, bump/normal and texture-channel JSON configuration.
- `icons/`: Shelf icon resources (`materialConvert.svg`, `materialConvert-32.png`, `materialConvert-48.png`).
- `docs/`: bilingual guides, reference, development and verification documents, installation guide and changelog.
- `VERSION`, `README.md` and `LICENSE`.

Development files such as tests, repository scripts, workflow definitions and local tooling are not part of the release package; they exist only in the source repository. Runtime history under `logs/` is not included in the release package either; it is created under the installation root (`materialConvert/`) to store Markdown operation reports and raw logs.

## Verify and extract

1. Download `materialConvert_v1.1.2.zip` and its `.sha256` sidecar. Verify the archive hash, for example in PowerShell:

   ```powershell
   Get-FileHash .\materialConvert_v1.1.2.zip -Algorithm SHA256
   ```

   Compare the result with the hash in `materialConvert_v1.1.2.zip.sha256`. The sidecar contains `<hash>  <file name>`. A mismatch means the download is corrupted or was altered; obtain a fresh copy.

2. Extract the archive and keep the complete top-level `materialConvert/` folder. Do not remove files inside it.

## Install from the release archive

1. In Maya, drag `materialConvert/install.py` into the viewport. You can also execute that file from Maya's Python environment.
2. Review the English dark-themed installer window (`materialConvert Installer v1.1.2`, styled from `material_convert/ui/styles.py`). The **Package and current installation** section shows the package version, installer package location, existing copy status and Shelf status. No installation mode is preselected, and **Install** stays disabled until you choose one. Nothing is written to the package folder, the Maya user scripts folder or the Shelf before you confirm; **Cancel** or closing the window leaves everything unchanged.
3. Choose one mode and click **Install**:
   - **In-place reference (no files are copied):** the Shelf button launches `main.py` from the extracted package folder. Keep that folder in place; if you move or rename it, drag the new location's `install.py` into Maya again to repair the Shelf button. The dialog shows the exact launch path.
   - **Copy installation:** the release files are copied to `materialConvert/` inside Maya's user scripts folder (`cmds.internalVar(userScriptDir=True)`). The Shelf button launches that copy. After a successful copy installation, the extracted source folder can be deleted and the tool still runs. If the destination is not allowed, the dialog disables this option and shows the reason.
4. For a copy installation over an existing managed copy, **Install** asks for overwrite confirmation before writing anything. The prompt shows the detected old version and location and the backup folder; **No** is the default. Confirm with **Yes** to move the complete old folder, including any custom JSON configuration under `config/`, into a unique backup directory and install the new package configuration there.
5. On success, if an old copy was replaced, an information box reports the exact backup path. The installer then opens the installed `main.py` automatically; the main window title shows `Material Builder & Converter v1.1.2`. The first installation creates one `materialConvert` Shelf button on the current Shelf using the bundled material-sphere icon; reinstalling updates an existing managed button in place.
6. If installation fails, an error dialog explains the failure. The installer restores the destination folder and the Shelf button where possible and reports any rollback failure instead of hiding it. If installation succeeded but the main window fails to open, a dialog reports that the install completed and tells you to use the Shelf button or launch manually.

### Manual launch without the Shelf button

The installed or extracted release can also be started from Maya's Script Editor (Python). Replace `<install-folder>` with the absolute folder that contains `materialConvert`:

```python
import runpy
runpy.run_path(r"<install-folder>/materialConvert/main.py", run_name="__main__")
```

- `run_name="__main__"` is required; that is what opens the window. Replace `<install-folder>` with the folder containing `materialConvert` (use an absolute path; the placeholder itself is not a valid directory name).
- `main.py` resolves the project root from its own path, loads `material_convert` by absolute path and does not add to or reorder `sys.path`; other tools' modules are not touched.
- Running the command again closes the previous window and reloads the package. It refuses to reload while a conversion, batch build, colorspace write, node tool action or configuration validation is running. Only this project's `material_convert` modules are refreshed.
- Older Shelf buttons that insert the project root into `sys.path` and execute `main.py` remain supported. Use the installer, the command above or an existing Shelf button.

### Shelf button management

The installer identifies its button by a stable marker on the first line of the button command and searches every shelf. When a managed button already exists, it is updated in place with the new command and icon; when several managed buttons exist, the dialog reports that only the first is updated. Unrelated Shelf buttons are never modified. When no managed button is found, the installer creates one on the current Shelf using the material-sphere icon and saves the Shelf layout so the button remains after restarting Maya.

Reinstalling or switching between in-place reference and copy mode updates the same managed button rather than creating a duplicate. Switching modes preserves the other folder: installing in place does not delete an existing copy in the Maya user scripts folder, and installing a copy does not delete the extracted source folder.

### Existing copy installations, backups and failure recovery

For a copy installation, the destination is `materialConvert/` inside Maya's user scripts folder. When a managed installation already exists there, the installer dialog shows its detected version and location. After you choose copy mode and click **Install**, an overwrite confirmation asks before any change. The complete old destination folder, including custom JSON configuration added under `config/`, is moved to a unique directory under the sibling `materialConvert_backups/` folder next to the installed `materialConvert/` folder. The new package configuration is then enabled at the destination; old custom configuration is not merged, so copy anything you still need from the reported backup path.

The installer refuses to modify unsafe or ambiguous destinations and shows copy installation as unavailable with the reason:

- The destination is a file, an unknown folder that is not a materialConvert installation, a symbolic link, a junction or a reparse point.
- The destination is the same as, or nested with, the installer package folder.
- The Maya user scripts folder does not exist.
- The backup path is a symbolic link, junction, reparse point or a non-folder entry.
- The installer package folder is incomplete.

Symlinks, junctions, reparse points or unsupported entries inside an otherwise complete package are refused during copying and reported as an installation failure.

Copy installation stages the new files in a temporary staging folder inside the Maya user scripts folder, backs up an existing managed folder, places the new folder, updates the Shelf button and saves the Shelf layout. If copying, placing the files, updating the Shelf button or saving the Shelf fails, the installer rolls back the destination folder and the Shelf button. A partially updated existing button is restored with its previous command, icon and command type. An empty backup folder created for the attempt is removed when possible. Any rollback issue, including a remaining backup path or Shelf problem, is reported in the failure message.

## Upgrade

1. Extract the new release archive to a fresh folder and drag the new `install.py` into Maya.
2. For a copy installation, the dialog shows the installed copy version and location. Confirm the overwrite prompt to move the complete old folder to `materialConvert_backups/` and enable the new package configuration. Copy any custom JSON configuration you still need from the backup path shown in the success message.
   For a copy update over an existing installation, the installer preserves and merges the old installation's `logs/` history into the new copy (the old directory also remains in the backup); a copy, preservation or placement failure follows the normal rollback of the old folder and Shelf.
3. For an in-place reference, replace the old package folder with the extracted new folder, or extract the new package to a new folder, then drag the new `install.py` into Maya. The existing managed Shelf button is updated to the new path and version. In-place installation does not remove an old copy installation; remove it manually if no longer wanted. Before replacing an old package folder in place, manually copy or move its `logs/` directory into the new package folder if you want to keep that history.
4. After success the installer opens the updated main window automatically. Check the version in the installer dialog and the main window title (`Material Builder & Converter v1.1.2`).

## Manual uninstall

There is no standalone uninstaller. To remove materialConvert manually:

1. Close the Material Builder & Converter window in Maya.
2. Remove the `materialConvert` Shelf button: open Maya's **Shelf Editor**, select the shelf containing the button, delete the button and save the Shelf. Removing the button does not delete any files.
3. For a copy installation, run `cmds.internalVar(userScriptDir=True)` in Maya's Script Editor to find the user scripts folder, then delete only the `materialConvert` folder inside it. Delete the sibling `materialConvert_backups` folder too if you no longer need old configuration backups; keep it to preserve them.
4. For an in-place reference, delete the extracted package folder after removing the Shelf button, or simply keep it. If the source folder was already deleted, the Shelf button would have failed until recreated or removed; removing the Shelf button is still enough.
5. Restart Maya only if you want to confirm the Shelf button is gone. The Shelf layout saved by the installer persists across restarts.

Do not delete other folders inside Maya's user scripts folder. The installer only manages `materialConvert/` and creates the sibling `materialConvert_backups/` folder when backing up an overwritten copy.

## Before you start using the tool

**Save the scene before converting.** Cross-renderer conversion replaces upstream color-correction (CC) chains in place, including intermediate and serial CC nodes, and redirects every downstream signal plug to the replacement, including unselected materials that share the same CC. Old CC nodes and intermediate nodes stay in the scene; no clones or compensation nodes are created. Same-renderer conversion reuses the existing CC chain unchanged. A shared source CC is converted once per batch and reused, and a failed material rolls back its own CC rewiring and reports rollback failures while earlier successful materials remain converted. Batch conversion is one Undo step. See the [User Guide](guide/USER_GUIDE.md) for all six tabs and the full conversion notes.

## Troubleshooting

- **The installer window does not appear:** run the installer inside Maya with a Shelf bar and drag `install.py` from the extracted `materialConvert` folder into the viewport. Dragging executes in Maya's Python environment; running outside Maya cannot install the Shelf button. If the installer reports that it could not locate the extracted package folder, drag `install.py` directly from the complete extracted `materialConvert` folder.
- **Copy installation is unavailable:** the destination or backup path is unsafe, the user scripts folder is missing, or the destination overlaps the installer package folder. Inspect and move or remove the destination manually, or choose in-place reference.
- **The Shelf button opens nothing after moving the package:** an in-place reference points to the old absolute path. Drag `install.py` from the package's new location again to update the button.
- **Maya reports that the Shelf could not be saved:** check that Maya's user profile and Shelf are writable. The installer restores files and the Shelf button on failure and reports the reason; fix the profile permissions and try again.
- **Several old materialConvert buttons exist on shelves:** the installer updates only the first managed button found and reports this in the dialog. Delete any extra old managed buttons in the Shelf Editor if needed.
- **A renderer cannot be used:** renderer plug-ins are loaded by Maya. Install and enable the target plug-in, then run **Log → Validate All JSON Configs**. Materials that depend on a missing or failed plug-in are skipped or reported there rather than treated as spelling errors.
- **The tool is busy when reloaded:** a conversion, batch build, colorspace write, node tool action or configuration validation is still running. Wait for it to finish, then run the launch command again.

See the [User Guide](guide/USER_GUIDE.md), [Compatibility](guide/COMPATIBILITY.md) and [Changelog](CHANGELOG.md) for usage, supported material limits and version history.
