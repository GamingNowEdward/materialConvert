#!/usr/bin/env python3
"""Verify the built materialConvert release package in isolated mayapy profiles.

Parent mode extracts the release ZIP into a temporary directory whose path
contains spaces and non-ASCII characters, runs one isolated mayapy process to
load the package and exercise the copy-installation transaction with an
in-memory Shelf adapter, deletes the extracted source, then runs a second
fresh-profile mayapy process that loads the installed copy.  Only synthetic
temp directories and throwaway MAYA_APP_DIR profiles are used; no user profile,
scene, renderer plug-in or render is touched.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ARCHIVE = REPO_ROOT / "dist" / "materialConvert_v1.1.2.zip"
PROFILE_PREFIX = "materialConvert-release-profile-"
MARKER_ENV = "MATERIALCONVERT_RELEASE_PROFILE"
USER_SCRIPTS_ENV = "MATERIALCONVERT_RELEASE_USER_SCRIPTS"
RESULT_ENV = "MATERIALCONVERT_RELEASE_RESULT"
RUN_MODE_ENV = "MATERIALCONVERT_RELEASE_MODE"
ROOT_ENV = "MATERIALCONVERT_RELEASE_ROOT"


def _safe_extract(archive_path: Path, destination: Path) -> Path:
    with zipfile.ZipFile(archive_path, "r") as archive:
        bad = archive.testzip()
        if bad is not None:
            raise RuntimeError("release archive CRC failure: %s" % bad)
        names = archive.namelist()
        if not names:
            raise RuntimeError("release archive is empty")
        roots = {name.split("/")[0] for name in names}
        if roots != {"materialConvert"}:
            raise RuntimeError("unexpected archive top-level paths: %r" % sorted(roots))
        for name in names:
            if name.startswith("/") or "\\" in name or ":" in name:
                raise RuntimeError("unsafe archive member path: %s" % name)
            parts = name.split("/")
            if any(part in ("", ".", "..") for part in parts) or name.endswith("/"):
                raise RuntimeError("unsafe archive member path: %s" % name)
        archive.extractall(str(destination))
    root = destination / "materialConvert"
    if not root.is_dir():
        raise RuntimeError("extracted materialConvert folder is missing")
    return root


def _parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", default=str(DEFAULT_ARCHIVE))
    parser.add_argument("--mayapy", default=os.environ.get("MAYAPY", ""))
    parser.add_argument("--isolated-process", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--report", default=None, help="optional JSON report output path")
    return parser.parse_args()


def _find_mayapy(explicit):
    if explicit and Path(explicit).is_file():
        return str(Path(explicit))
    env_path = os.environ.get("MAYAPY")
    if env_path and Path(env_path).is_file():
        return env_path
    program_files = os.environ.get("ProgramFiles", "")
    if program_files:
        candidate = Path(program_files) / "Autodesk" / "Maya2024" / "bin" / "mayapy.exe"
        if candidate.is_file():
            return str(candidate)
    raise SystemExit("mayapy.exe not found; pass --mayapy or set MAYAPY")


def _require_isolated_profile():
    profile = os.environ.get("MAYA_APP_DIR", "")
    marker = os.environ.get(MARKER_ENV, "")
    if not profile or not marker:
        raise RuntimeError("isolated process requires an isolated MAYA_APP_DIR and profile marker")
    if os.path.normcase(os.path.abspath(profile)) != os.path.normcase(os.path.abspath(marker)):
        raise RuntimeError("isolated process MAYA_APP_DIR does not match its isolation marker")
    if PROFILE_PREFIX not in Path(profile).name:
        raise RuntimeError("isolated process refuses to use a non-temp profile: %s" % profile)
    return profile


def _load_main(root: Path):
    import runpy

    before_path = list(sys.path)
    scope = runpy.run_path(str(root / "main.py"), run_name="main")
    after_path = list(sys.path)
    if after_path != before_path:
        raise RuntimeError("main.py modified sys.path")
    if not callable(scope.get("show")):
        raise RuntimeError("main.py did not expose show()")
    return before_path == after_path


def _inspect_loaded(root: Path):
    import importlib
    import sys as process_sys

    package = importlib.import_module("material_convert")
    loader_module = importlib.import_module("material_convert.core.config.loader")
    loader = loader_module.ConfigLoader()
    material_configs = loader.get_all_material_configs()
    version_file = (root / "VERSION").read_text(encoding="utf-8-sig").strip()
    modules = {}
    for name, module in sorted(process_sys.modules.items()):
        if name == "material_convert" or name.startswith("material_convert."):
            file_path = getattr(module, "__file__", None)
            if file_path:
                modules[name] = os.path.normcase(os.path.realpath(file_path))
    return {
        "version": getattr(package, "__version__", None),
        "version_file": version_file,
        "renderers": sorted({config.renderer for config in material_configs.values()}),
        "material_types": sorted(material_configs),
        "material_count": len(material_configs),
        "cc_types": sorted(loader.get_all_cc_configs()),
        "cc_targets": sorted(
            renderer for renderer in ("arnold", "redshift", "renderman", "vray")
            if loader.get_cc_target_config(renderer) is not None
        ),
        "builder_naming": bool(loader.get_builder_naming()),
        "texture_channels": bool(loader.get_texture_channels()),
        "config_dir": loader_module.default_config_dir(),
        "modules": modules,
    }


class _FakeShelf:
    """Minimal in-memory Shelf adapter for the copy-install transaction."""

    def __init__(self, script_dir):
        self.script_dir = str(script_dir)
        self.shelves = ["Polygons"]
        self.current = "Polygons"
        self.buttons = {"Polygons": []}
        self.next_id = 1
        self.saves = 0

    def user_script_dir(self):
        return self.script_dir

    def current_shelf(self):
        return self.current

    def list_shelves(self):
        return list(self.shelves)

    def list_buttons(self, shelf):
        return [dict(item) for item in self.buttons.get(shelf, [])]

    def create_button(self, shelf, command, image, label, annotation):
        name = "shelfButton%d" % self.next_id
        self.next_id += 1
        self.buttons.setdefault(shelf, []).append(
            {
                "name": name,
                "shelf": shelf,
                "command": command,
                "image": image,
                "label": label,
                "annotation": annotation,
                "source_type": "python",
            }
        )
        return name

    def update_button(self, name, command, image, source_type="python"):
        for items in self.buttons.values():
            for item in items:
                if item["name"] == name:
                    item["command"] = command
                    item["image"] = image
                    item["source_type"] = source_type
                    return
        raise RuntimeError("button not found")

    def delete_button(self, name):
        self.buttons[self.current] = [b for b in self.buttons[self.current] if b["name"] != name]

    def save_shelves(self):
        self.saves += 1


def _isolated_process_main(args) -> int:
    _require_isolated_profile()
    root = Path(os.environ.get(ROOT_ENV, "")).resolve()
    run_mode = os.environ.get(RUN_MODE_ENV, "")
    result_path = Path(os.environ.get(RESULT_ENV, ""))
    result = {"run_mode": run_mode, "profile": os.environ.get("MAYA_APP_DIR"), "root": str(root)}
    import maya.standalone

    maya.standalone.initialize(name="python")
    try:
        if run_mode == "source_load_and_copy":
            _load_main(root)
            result["loaded"] = _inspect_loaded(root)
            import importlib.util

            spec = importlib.util.spec_from_file_location("mc_release_install", root / "install.py")
            installer = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(installer)
            user_scripts = Path(os.environ[USER_SCRIPTS_ENV])
            user_scripts.mkdir(parents=True, exist_ok=True)
            backend = _FakeShelf(user_scripts)
            installed = installer.perform_install(root, "copy", backend)
            result["install"] = {
                "mode": installed.mode,
                "version": installed.version,
                "installed_root": installed.installed_root,
                "main_path": installed.main_path,
                "image_path": installed.image_path,
                "shelf_action": installed.shelf_action,
                "shelf": installed.shelf,
                "backup_path": installed.backup_path,
                "button_count": len(backend.buttons["Polygons"]),
                "saves": backend.saves,
            }
        elif run_mode == "installed_copy_load":
            _load_main(root)
            result["loaded"] = _inspect_loaded(root)
            source_path = os.environ.get("MATERIALCONVERT_RELEASE_SOURCE_PATH", "")
            result["source_exists"] = bool(source_path and os.path.exists(source_path))
            result["main_exists"] = (root / "main.py").is_file()
            result["install_exists"] = (root / "install.py").is_file()
            result["license_exists"] = (root / "LICENSE").is_file()
            result["icon_exists"] = (root / "icons" / "materialConvert-32.png").is_file()
        else:
            raise RuntimeError("unknown isolated-process run mode: %r" % run_mode)
    finally:
        try:
            maya.standalone.uninitialize()
        except Exception:
            pass
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def _run_isolated_process(mayapy, process_script, profile, run_mode, root, result_path, extra_env=None):
    env = os.environ.copy()
    env["MAYA_APP_DIR"] = str(profile)
    env[MARKER_ENV] = str(profile)
    env[RUN_MODE_ENV] = run_mode
    env[ROOT_ENV] = str(root)
    env[RESULT_ENV] = str(result_path)
    if extra_env:
        env.update(extra_env)
    command = [mayapy, "-B", str(process_script), "--isolated-process"]
    completed = subprocess.run(
        command,
        env=env,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=240,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "isolated mayapy process failed (run_mode %s, exit %s)\nstdout:\n%s\nstderr:\n%s"
            % (run_mode, completed.returncode, completed.stdout, completed.stderr)
        )
    if not result_path.is_file():
        raise RuntimeError(
            "isolated mayapy process wrote no result (run_mode %s)\nstdout:\n%s\nstderr:\n%s"
            % (run_mode, completed.stdout, completed.stderr)
        )
    return json.loads(result_path.read_text(encoding="utf-8")), completed.stdout, completed.stderr


def _check(condition, message, errors):
    if not condition:
        errors.append(message)


def _parent_main(args) -> int:
    archive_path = Path(args.archive).resolve()
    if not archive_path.is_file():
        raise SystemExit("release archive not found: %s" % archive_path)
    mayapy = _find_mayapy(args.mayapy)
    process_script = Path(__file__).resolve()
    temp_base = Path(tempfile.mkdtemp(prefix="materialConvert-release-verify-"))
    source_profile = Path(tempfile.mkdtemp(prefix=PROFILE_PREFIX))
    installed_profile = Path(tempfile.mkdtemp(prefix=PROFILE_PREFIX))
    errors = []
    report = {
        "archive": str(archive_path),
        "mayapy": mayapy,
        "isolated_profiles": [str(source_profile), str(installed_profile)],
        "temp_base": str(temp_base),
    }
    try:
        extracted_parent = temp_base / "\u53d1\u5e03 \u5305"
        extracted_parent.mkdir()
        source_root = _safe_extract(archive_path, extracted_parent)
        version = (source_root / "VERSION").read_text(encoding="utf-8-sig").strip()
        report["version"] = version
        user_scripts = temp_base / "\u7528\u6237 \u811a\u672c"
        installed_root = user_scripts / "materialConvert"
        source_result_path = temp_base / "source_process.json"
        report["source_process"], source_stdout, source_stderr = _run_isolated_process(
            mayapy,
            process_script,
            source_profile,
            "source_load_and_copy",
            source_root,
            source_result_path,
            extra_env={USER_SCRIPTS_ENV: str(user_scripts)},
        )
        source_root_text = os.path.normcase(os.path.realpath(str(source_root)))
        loaded_source = report["source_process"]["loaded"]
        _check(loaded_source["version"] == version, "source process package version differs from VERSION", errors)
        _check(loaded_source["version_file"] == version, "source process VERSION file mismatch", errors)
        _check(loaded_source["renderers"] == ["arnold", "redshift", "renderman", "vray"], "source process renderers differ: %r" % (loaded_source["renderers"],), errors)
        _check(loaded_source["material_count"] == 7, "source process expected 7 material configs, got %r" % (loaded_source["material_count"],), errors)
        _check(
            loaded_source["material_types"] == [
                "PxrSurface", "RedshiftMaterial", "RedshiftOpenPBRMaterial", "RedshiftStandardMaterial",
                "VRayMtl", "aiOpenPBRSurface", "aiStandardSurface",
            ],
            "source process material types differ: %r" % (loaded_source["material_types"],),
            errors,
        )
        _check(loaded_source["cc_types"] == ["PxrColorCorrect", "RedshiftColorCorrection", "VRayColorCorrection", "aiColorCorrect", "colorCorrect"], "source process CC types differ: %r" % (loaded_source["cc_types"],), errors)
        _check(loaded_source["cc_targets"] == ["arnold", "redshift", "renderman", "vray"], "source process CC targets differ: %r" % (loaded_source["cc_targets"],), errors)
        _check(loaded_source["builder_naming"] is True, "source process builder naming config missing", errors)
        _check(loaded_source["texture_channels"] is True, "source process texture channel config missing", errors)
        _check(
            os.path.normcase(os.path.realpath(loaded_source["config_dir"]))
            == os.path.normcase(os.path.realpath(str(source_root / "config"))),
            "source process loaded configuration outside the release root",
            errors,
        )
        for module_name, module_path in loaded_source["modules"].items():
            _check(
                module_path == source_root_text or module_path.startswith(source_root_text + os.sep),
                "source process module loaded outside release source (%s): %s" % (module_name, module_path),
                errors,
            )
        install_info = report["source_process"]["install"]
        _check(install_info["mode"] == "copy", "install mode is not copy", errors)
        _check(install_info["version"] == version, "installed version mismatch", errors)
        _check(os.path.normcase(os.path.realpath(install_info["installed_root"])) == os.path.normcase(os.path.realpath(str(installed_root))), "installed root path mismatch", errors)
        _check(install_info["backup_path"] is None, "initial copy install unexpectedly backed up an installation", errors)
        _check(install_info["button_count"] == 1, "fake shelf button count is not 1", errors)
        _check(install_info["saves"] == 1, "fake shelf save count is not 1", errors)
        for expected in (
            "install.py",
            "main.py",
            "VERSION",
            "README.md",
            "LICENSE",
            "material_convert/__init__.py",
            "config/renderers.json",
            "docs/INSTALL.md",
            "docs/INSTALL_zh.md",
            "docs/CHANGELOG.md",
            "icons/materialConvert-32.png",
            "icons/materialConvert-48.png",
            "icons/materialConvert.svg",
        ):
            _check((installed_root / expected).is_file(), "installed copy missing %s" % expected, errors)
        _check(not any("__pycache__" in str(path) for path in installed_root.rglob("*")), "installed copy contains cache directories", errors)
        _check(os.path.normcase(os.path.realpath(str(source_root))) == source_root_text and (source_root / "main.py").is_file(), "extracted source changed unexpectedly", errors)

        shutil.rmtree(str(source_root))
        _check(not source_root.exists(), "extracted source folder still exists after deletion", errors)
        installed_result_path = temp_base / "installed_copy_process.json"
        report["installed_copy_process"], installed_stdout, installed_stderr = _run_isolated_process(
            mayapy,
            process_script,
            installed_profile,
            "installed_copy_load",
            installed_root,
            installed_result_path,
            extra_env={"MATERIALCONVERT_RELEASE_SOURCE_PATH": str(source_root)},
        )
        loaded_copy = report["installed_copy_process"]["loaded"]
        installed_root_text = os.path.normcase(os.path.realpath(str(installed_root)))
        _check(report["installed_copy_process"].get("source_exists") is False, "installed-copy process source-existence flag is wrong", errors)
        _check(report["installed_copy_process"].get("main_exists") is True, "installed-copy process main.py missing", errors)
        _check(report["installed_copy_process"].get("install_exists") is True, "installed-copy process install.py missing", errors)
        _check(report["installed_copy_process"].get("license_exists") is True, "installed-copy process LICENSE missing", errors)
        _check(report["installed_copy_process"].get("icon_exists") is True, "installed-copy process icon missing", errors)
        _check(loaded_copy["version"] == version, "installed-copy process package version differs from VERSION", errors)
        _check(loaded_copy["version_file"] == version, "installed-copy process VERSION file mismatch", errors)
        _check(loaded_copy["renderers"] == ["arnold", "redshift", "renderman", "vray"], "installed-copy process renderers differ: %r" % (loaded_copy["renderers"],), errors)
        _check(loaded_copy["material_count"] == 7, "installed-copy process expected 7 material configs, got %r" % (loaded_copy["material_count"],), errors)
        _check(loaded_copy["cc_types"] == ["PxrColorCorrect", "RedshiftColorCorrection", "VRayColorCorrection", "aiColorCorrect", "colorCorrect"], "installed-copy process CC types differ: %r" % (loaded_copy["cc_types"],), errors)
        _check(loaded_copy["cc_targets"] == ["arnold", "redshift", "renderman", "vray"], "installed-copy process CC targets differ: %r" % (loaded_copy["cc_targets"],), errors)
        _check(
            os.path.normcase(os.path.realpath(loaded_copy["config_dir"]))
            == os.path.normcase(os.path.realpath(str(installed_root / "config"))),
            "installed-copy process loaded configuration outside the installed copy",
            errors,
        )
        for module_name, module_path in loaded_copy["modules"].items():
            _check(
                module_path == installed_root_text or module_path.startswith(installed_root_text + os.sep),
                "installed-copy process module loaded outside installed copy (%s): %s" % (module_name, module_path),
                errors,
            )
        report["ok"] = not errors
        report["errors"] = errors
        report["source_process_stdout_tail"] = source_stdout[-1000:]
        report["source_process_stderr_tail"] = source_stderr[-1000:]
        report["installed_copy_process_stdout_tail"] = installed_stdout[-1000:]
        report["installed_copy_process_stderr_tail"] = installed_stderr[-1000:]
        if args.report:
            report_path = Path(args.report)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(
            "RELEASE_MAYAPY_VERIFY %s: version=%s extracted=%s installed=%s"
            % ("PASS" if not errors else "FAIL", version, source_root_text, installed_root_text)
        )
        if errors:
            for message in errors:
                print("  ERROR: %s" % message, file=sys.stderr)
            return 1
        return 0
    finally:
        for path in (source_profile, installed_profile, temp_base):
            try:
                if path.exists():
                    shutil.rmtree(str(path))
            except Exception:
                pass


def main(argv=None) -> int:
    args = _parse_args()
    if len(sys.argv) > 1 and argv is None:
        if "--isolated-process" in sys.argv:
            return _isolated_process_main(args)
        return _parent_main(args)
    if args.isolated_process:
        return _isolated_process_main(args)
    return _parent_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
