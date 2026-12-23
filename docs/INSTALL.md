# Installation, upgrade and manual uninstall

[Chinese guide](INSTALL_zh.md) · [Main README](../README.md) · [Changelog](CHANGELOG.md)

materialConvert v1.0.0 is a standalone Maya tool package for Maya 2024+ (Windows using the PySide bundled with Maya). The release archive is `materialConvert_v1.0.0.zip` with a single top-level `materialConvert/` folder. A `.sha256` sidecar accompanies the archive.

## Requirements and limits

- **Supported: Maya 2024+ on Windows** using the PySide bundled with Maya. The offline suite runs on Python 3.11+ with PySide6; Maya 2024 integration tests use `mayapy`. The installer requires a running Maya GUI with a Shelf bar.
- The tool itself has no external runtime dependencies and uses `maya.cmds` only.
- Converting or building materials requires the target renderer plug-ins (Arnold / Redshift / V-Ray) for the materials you use; see the [main README](../README.md) for supported material types and conversion limits.
- There is no separate uninstaller. Use the manual steps below.

## Package contents

The release package contains:

- `install.py`: the standalone installer entry point.
- `main.py` and `material_convert/`: the material conversion, building and scene-management application.
- `config/`: renderer, material, color-correction, colorspace, bump/normal and texture-channel JSON configuration.
- `icons/`: the Shelf icon (`materialConvert.svg`, `materialConvert-32.png`, `materialConvert-48.png`).
- `VERSION`, `README.md`, `LICENSE` and `docs/`: version, English/Chinese documentation, license and changelog.

Development files (`tests/`, `scripts/`, `AGENTS.md`, repository workflows, screenshots sources and local tooling) are not part of the release package.

## Install from the release archive

1. Download `materialConvert_v1.0.0.zip` and its `.sha256` sidecar. Verify the archive hash, for example in PowerShell:

   ```powershell
   Get-FileHash .\materialConvert_v1.0.0.zip -Algorithm SHA256
   ```

   Compare the output with the hash in `materialConvert_v1.0.0.zip.sha256` (the sidecar contains `<hash>  <file name>`). A mismatch means the download is corrupted or altered; obtain a fresh copy.

2. Extract the archive and keep the complete top-level `materialConvert/` folder. Do not remove files from inside it.

3. In Maya, drag `materialConvert/install.py` into the viewport. You can also execute that file from Maya's Python environment if needed.

4. Review the English dark-themed installer window. It shows the package version and both actual installation paths. No installation mode is preselected, and the Install button stays disabled until you choose one. Nothing is written to the package folder, the Maya user scripts folder or the Shelf before you confirm. Cancel or closing the window leaves everything unchanged.

5. Choose one mode and click Install:
   - **In-place reference (no files are copied):** the Shelf button launches `main.py` from the extracted package folder. Keep that folder in place. If you move or rename it, drag the new location's `install.py` into Maya again to repair the Shelf button.
   - **Copy installation:** the release files are copied to `materialConvert/` inside Maya's user script folder (`cmds.internalVar(userScriptDir=True)`). The Shelf button launches the copy in that folder. After a successful copy install, the extracted source folder can be deleted and the tool still runs.

6. On success the installer opens the Material Builder & Converter main window automatically. The window title displays the version (`Material Builder & Converter v1.0.0`). The first installation creates one materialConvert Shelf button on the current Shelf using the material-sphere icon.

### Manual launch without the Shelf button

The release can also be launched from Maya's Script Editor (Python). Replace `<install-folder>` with the absolute folder that contains `materialConvert`:

```python
import runpy
runpy.run_path(r"<install-folder>/materialConvert/main.py", run_name="__main__")
```

`run_name="__main__"` is required to open the window. `main.py` finds the project root from its own path, loads `material_convert` by absolute path and does not change `sys.path`. Older Shelf buttons that insert the project root into `sys.path` and execute `main.py` remain supported. Use the installer, this command or an existing Shelf button.

### Shelf button management

The installer identifies its button by a stable marker in the button command and searches across all shelves. Reinstalling or switching between in-place and copy mode updates that existing button in place instead of creating duplicates; unrelated Shelf buttons are not modified. The installer saves the Shelf layout and the button remains after restarting Maya.

Switching modes preserves the other folder. Installing in-place does not delete an existing copy in the Maya user scripts folder, and installing a copy does not delete the extracted source folder.

### Existing copy installations, backups and failure recovery

When a managed copy installation already exists at the destination, the installer dialog shows its detected version and location. Clicking Install asks for overwrite confirmation before changing anything. If confirmed, the complete old destination folder, including custom JSON configuration added under `config/`, is moved to a unique directory under the sibling `materialConvert_backups/` folder next to the installed `materialConvert/` folder. The success message reports the exact backup path. The new package configuration is then enabled at the destination.

The installer refuses to overwrite unknown folders, symbolic links, junctions or reparse points, and it refuses copy destinations that are the same as or nested with the installer package folder. Such destinations are left untouched and the copy option is shown as unavailable. If copying, saving the Shelf layout or updating the Shelf button fails, the installer rolls back the destination folder and the Shelf button; if updating the existing button fails partway, its previous command, icon and command type are restored, and if any rollback itself fails the message reports the remaining backup path or Shelf issue instead of hiding it.

## Upgrade

1. Extract the new release archive to a fresh folder and drag the new `install.py` into Maya.
2. For a copy installation, the dialog shows the installed copy version and location. Confirm the overwrite prompt to move the complete old folder to `materialConvert_backups/` and enable the new package configuration. The success message shows the backup location; copy any custom JSON configuration you still need from that backup.
3. For an in-place reference, replace the old package folder with the extracted new folder (or extract the new package to a new folder) and drag the new `install.py` into Maya. The existing managed Shelf button is updated to the new path and version. The in-place mode does not remove any old copy installation; remove it manually if no longer wanted.
4. The installer automatically opens the updated main window after success. Version v1.0.0 can be checked in the installer dialog and the main window title.

## Manual uninstall

There is no standalone uninstaller. To remove materialConvert manually:

1. Close the Material Builder & Converter window in Maya.
2. Remove the materialConvert Shelf button: in Maya, open **Shelf Editor**, select the shelf containing the button, select the materialConvert button and delete it, then save the Shelf. Removing the button does not delete any files.
3. For a copy installation, find Maya's user scripts folder by running `cmds.internalVar(userScriptDir=True)` in Maya's Script Editor and delete only the `materialConvert` folder inside it. If you no longer need old configuration backups, delete the sibling `materialConvert_backups` folder as well; keep it if you want to preserve backups.
4. For an in-place reference, delete the extracted package folder (or simply keep it) after removing the Shelf button. If the source folder was already deleted, the button would have failed until recreated or removed; deleting the Shelf button is still enough.
5. Restart Maya only if you want to confirm the Shelf button is gone. Shelf layout changes saved by the installer persist across restarts.

Do not delete other folders inside Maya's user scripts folder; the installer only manages `materialConvert/` and creates a sibling `materialConvert_backups/` when backing up an overwritten copy.

## Troubleshooting

- **The installer window does not appear:** make sure you are in Maya with a Shelf bar and drag `install.py` from the extracted `materialConvert` folder into the viewport. Dragging is executed in Maya's Python environment; outside Maya the script cannot install the Shelf button.
- **Copy installation is unavailable:** the destination is an unknown folder, a link or overlaps the installer package folder. Move or remove that destination manually after checking its contents, or choose the in-place reference.
- **The Shelf button opens nothing after moving the package:** in-place references point to the old absolute path. Drag `install.py` from the package's new location again to update the button.
- **Maya reports that the Shelf could not be saved:** check that Maya's user profile and Shelf are writable. The installer restores files and the button on failure and reports the reason; fix the profile permissions and try again.
- **The converter cannot use a renderer:** renderer plug-ins are loaded by Maya; install and enable the target plug-in, then run **Log → Config Validation**.

See the [main README](../README.md) for conversion usage, renderer limits and source-repository verification.
