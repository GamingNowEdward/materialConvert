# PBR Material Converter

**English** | [简体中文](docs/README_zh.md)

Convert PBR materials between Arnold, Redshift, RenderMan and V-Ray in Maya. Build materials from texture sets individually or in batches, check texture color spaces and manage scene nodes.

Explicit operations also write Markdown reports with a structured body and raw `Detailed Log` under the installation's `logs/` folder, and the Converter tab's **Copy Report** menu copies the latest conversion body or full log. See [Copy Report](docs/guide/USER_GUIDE.md#copy-report) and the [Log tab and history](docs/guide/USER_GUIDE.md#log) for details.

## Quick start

1. Download `materialConvert_v1.1.2.zip` and its `.sha256` sidecar.
2. Verify the archive hash and extract the complete top-level `materialConvert/` folder.
3. In Maya, drag `materialConvert/install.py` into the viewport and follow the installer dialog.

Full release, backup, rollback and manual launch details are in [Installation, upgrade and manual uninstall](docs/INSTALL.md).

**Save the scene before converting.** Cross-renderer conversion replaces shared color-correction nodes in place and can change unselected materials. Details are in the [User Guide](docs/guide/USER_GUIDE.md).

## Documentation

### Guide

- [User Guide](docs/guide/USER_GUIDE.md) — launching the tool, the six interface tabs and daily operations
- [Compatibility](docs/guide/COMPATIBILITY.md) — supported Maya versions, renderers, material types and limits
- [Known limitations](docs/KNOWN_LIMITATIONS.md) — conversion losses and warnings by source and target

### Reference

- [Conversion](docs/reference/CONVERSION.md) — universal mappings, bump/normal, color correction, displacement and commit rules
- [Color Correction](docs/reference/COLOR_CORRECTION.md) — CC parameter mappings, target-mode selection and guards
- [Configuration](docs/reference/CONFIGURATION.md) — renderer registry, material, bumpNormal, CC, colorspace and texture-channel JSON

### Development

- [Architecture](docs/development/ARCHITECTURE.md) — modules, dependency rules and transaction boundaries
- [Testing](docs/development/TESTING.md) — offline suite, Maya integration suite and verification steps

### Verification

- [Materials](docs/verification/MATERIALS.md) — material conversion verification report
- [Color Correction](docs/verification/COLOR_CORRECTION.md) — CC conversion verification conditions, methods and results

### More

- [Installation, upgrade and manual uninstall](docs/INSTALL.md)
- [Changelog](docs/CHANGELOG.md)

## License

MIT
