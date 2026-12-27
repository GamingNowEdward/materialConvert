# Tests

English entry point for the source-only `tests/` tree. Test assets and scripts are not included in the user release package. Full layout, coverage, commands, live-scene workflow, the isolated-rendering CPU-thread constraint and evidence rules, release verification and the manual UI checklist are in the [testing guide](../docs/development/TESTING.md) ([Simplified Chinese](../docs/development/TESTING_zh.md)).

Project home: [README.md](../README.md) ([Simplified Chinese](../docs/README_zh.md)).

## Suites

- **Pure Python** (`tests/*.py`): no Maya required. `tests/conftest.py` stubs `maya.cmds` so modules import under regular Python with PySide6. Runs in CI.
- **mayapy integration** (`tests/mayapy/*.py`): drives real Maya nodes, connections, shading-engine wiring and available renderer plugins. Runs locally with Maya's `mayapy`; not part of CI.

`pytest.ini` ignores `tests/mayapy`, so plain pytest collects only the pure suite.

## Quick commands

```
python -m pytest tests/ -v
mayapy -m unittest discover -s tests/mayapy -t tests -v
mayapy tests/launcher_smoke.py
python scripts/check_no_silent_pass.py
python scripts/build_release.py --validate-only
```

- CI-equivalent pure run: set `QT_QPA_PLATFORM=offscreen` and run `python -m pytest tests/ -v --timeout=120`.
- Read the `[mayapy]` environment line before trusting a green run: missing renderer plugins cause skips, and the conversion matrix widens when they are installed.
- Never launch any render without the 20-thread rule and required actual-render evidence described in the testing guide.
