"""Offline tests for the standalone materialConvert installer.

The pure installer/transaction tests run without Qt.  The dialog tests use
PySide6/PySide2 in offscreen mode and skip when neither is available.
"""
from __future__ import annotations

import contextlib
import importlib.util
import inspect
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import ModuleType
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]


def _load_installer():
    spec = importlib.util.spec_from_file_location(
        "mc_installer_test_module", ROOT / "install.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


install = _load_installer()
QtWidgets = getattr(install, "QtWidgets", None)
QtCore = getattr(install, "QtCore", None)


class FakeShelfBackend:
    """In-memory Maya Shelf adapter with failure injection."""

    def __init__(self, script_dir, shelves=None, current="Polygons"):
        self.script_dir = str(script_dir)
        self.shelves = list(shelves or ["Polygons", "Custom"])
        self.current = current
        self.buttons = {shelf: [] for shelf in self.shelves}
        self.next_id = 1
        self.save_count = 0
        self.fail_create = False
        self.fail_update = False
        self.partial_update_fail_times = 0
        self.fail_after_partial_update = False
        self.fail_delete = False
        self.fail_save_times = 0
        self.calls = []

    def user_script_dir(self):
        return self.script_dir

    def current_shelf(self):
        return self.current

    def list_shelves(self):
        return list(self.shelves)

    def list_buttons(self, shelf):
        return [dict(item) for item in self.buttons.get(shelf, [])]

    def add_button(self, shelf, command, image="", label="existing", annotation="", source_type="python"):
        name = "shelfButton%d" % (self.next_id,)
        self.next_id += 1
        self.buttons.setdefault(shelf, []).append(
            {
                "name": name,
                "shelf": shelf,
                "command": command,
                "image": image,
                "label": label,
                "annotation": annotation,
                "source_type": source_type,
            }
        )
        return name

    def create_button(self, shelf, command, image, label, annotation):
        self.calls.append(("create", shelf))
        if self.fail_create:
            raise RuntimeError("create failed")
        name = self.add_button(
            shelf, command, image=image, label=label, annotation=annotation, source_type="python"
        )
        return "Shelf|%s|%s" % (shelf, name)

    def update_button(self, name, command, image, source_type="python"):
        self.calls.append(("update", name))
        if self.fail_update:
            raise RuntimeError("update failed")
        short = name.split("|")[-1]
        for shelf_items in self.buttons.values():
            for item in shelf_items:
                if item["name"] == short or item["name"] == name:
                    if self.partial_update_fail_times > 0:
                        self.partial_update_fail_times -= 1
                        item["command"] = command
                        item["image"] = image
                        if self.fail_after_partial_update:
                            self.fail_update = True
                        raise RuntimeError("partial update failed")
                    item["command"] = command
                    item["image"] = image
                    item["source_type"] = source_type
                    return
        raise RuntimeError("button not found: %s" % (name,))

    def delete_button(self, name):
        self.calls.append(("delete", name))
        if self.fail_delete:
            raise RuntimeError("delete failed")
        short = name.split("|")[-1]
        for shelf, shelf_items in self.buttons.items():
            for index, item in enumerate(shelf_items):
                if item["name"] == short or item["name"] == name:
                    del shelf_items[index]
                    return
        raise RuntimeError("button not found: %s" % (name,))

    def save_shelves(self):
        self.calls.append(("save",))
        if self.fail_save_times > 0:
            self.fail_save_times -= 1
            raise RuntimeError("save failed")
        self.save_count += 1

    def all_managed(self):
        found = []
        for shelf in self.shelves:
            for item in self.buttons.get(shelf, []):
                if install.is_managed_command(item.get("command", "")):
                    found.append(dict(item))
        return found


def make_package(root, version="v1.1.2"):
    """Create a minimal complete installer package at *root*."""
    root = Path(root)
    (root / "material_convert" / "ui").mkdir(parents=True, exist_ok=True)
    (root / "material_convert" / "core" / "config").mkdir(parents=True, exist_ok=True)
    (root / "config" / "material").mkdir(parents=True, exist_ok=True)
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "icons").mkdir(parents=True, exist_ok=True)
    (root / "LICENSE").write_text("MIT License stub\n", encoding="utf-8")
    shutil.copyfile(ROOT / "install.py", root / "install.py")
    shutil.copyfile(ROOT / "material_convert" / "ui" / "styles.py", root / "material_convert" / "ui" / "styles.py")
    shutil.copyfile(ROOT / "icons" / "materialConvert-32.png", root / "icons" / "materialConvert-32.png")
    (root / "main.py").write_text("print('STUB_MAIN_OK')\n", encoding="utf-8")
    (root / "VERSION").write_text(version + "\n", encoding="utf-8")
    (root / "README.md").write_text("# materialConvert stub\n", encoding="utf-8")
    (root / "material_convert" / "__init__.py").write_text(
        '__version__ = "%s"\n' % (version,), encoding="utf-8"
    )
    (root / "material_convert" / "ui" / "main_window.py").write_text(
        "def show():\n    pass\n", encoding="utf-8"
    )
    (root / "material_convert" / "core" / "config" / "__init__.py").write_text(
        "", encoding="utf-8"
    )
    (root / "config" / "renderers.json").write_text(
        '{"renderers": {"arnold": {"short_name": "ai"}}}\n', encoding="utf-8"
    )
    (root / "config" / "material" / "common.json").write_text("{}\n", encoding="utf-8")
    (root / "docs" / "README.md").write_text("# docs\n", encoding="utf-8")
    return root


def _remove_link(path):
    if not os.path.lexists(path):
        return
    if os.path.islink(path):
        os.unlink(path)
    else:
        os.rmdir(path)


def _make_directory_link(link, target):
    link = str(link)
    target = str(target)
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", link, target],
            capture_output=True,
            text=True,
        )
        return result.returncode == 0 and os.path.lexists(link)
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except OSError:
        return False


class InstallerFixture(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="materialConvert-installer-test-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), ignore_errors=True)
        self.source = make_package(self.tmp / "extract dir \u53d1\u5e03 'pkg'" / "materialConvert")
        self.scripts = self.tmp / "user scripts \u7528\u6237"
        self.scripts.mkdir(parents=True)
        self.backend = FakeShelfBackend(self.scripts)
        self.target = self.scripts / "materialConvert"
        self.backups = self.scripts / "materialConvert_backups"


class PureInstallerTests(InstallerFixture):

    def test_version_icons_and_package_consistency(self):
        self.assertEqual((ROOT / "VERSION").read_text(encoding="utf-8").strip(), "v1.1.2")
        spec = importlib.util.spec_from_file_location(
            "mc_installer_pkg_check", ROOT / "material_convert" / "__init__.py"
        )
        package = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(package)
        self.assertEqual(package.__version__, "v1.1.2")
        self.assertEqual(install.read_version(str(ROOT)), "v1.1.2")
        icon32 = ROOT / "icons" / "materialConvert-32.png"
        icon48 = ROOT / "icons" / "materialConvert-48.png"
        svg = ROOT / "icons" / "materialConvert.svg"
        self.assertTrue(icon32.is_file() and icon48.is_file() and svg.is_file())
        with open(icon32, "rb") as handle:
            header = handle.read(24)
        width, height = struct.unpack(">II", header[16:24])
        self.assertEqual((width, height), (32, 32))
        with open(icon48, "rb") as handle:
            header = handle.read(24)
        width, height = struct.unpack(">II", header[16:24])
        self.assertEqual((width, height), (48, 48))
        self.assertIn("<svg", svg.read_text(encoding="utf-8"))
        self.assertTrue(install.is_project_root(str(ROOT)))
        self.assertTrue(install.is_installer_root(str(ROOT)))
        self.assertFalse(install.is_project_root(str(self.source / "docs")))

    def test_shelf_command_roundtrip_with_unicode_space_and_quote(self):
        main_path = str(self.source / "main.py")
        command = install.build_shelf_command(main_path)
        self.assertTrue(command.startswith(install.SHELF_MARKER + "\n"))
        self.assertTrue(install.is_managed_command(command))
        self.assertFalse(install.is_managed_command("print('unrelated')"))
        self.assertFalse(install.is_managed_command("# unrelated comment\nprint('x')"))
        self.assertEqual(install.parse_main_path_from_command(command), main_path)
        compile(command, "<shelf-button>", "exec")
        self.assertNotIn("\u53d1\u5e03", command)  # ASCII-safe JSON literal
        self.assertIn("\\u53d1\\u5e03", command)

    def test_resolve_installer_root_from_file_and_exec_frame(self):
        install_py = str(self.source / "install.py")
        self.assertEqual(install._resolve_installer_root({"__file__": install_py}), str(self.source))
        scope = {}
        code = (
            "import importlib.util\n"
            "spec = importlib.util.spec_from_file_location('mc_probe_install', %r)\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "resolved = mod._resolve_installer_root({'__name__': '__main__'})\n"
            % (install_py,)
        )
        exec(compile(code, install_py, "exec"), scope)
        self.assertEqual(scope["resolved"], str(self.source))
        self.assertIsNone(install._resolve_installer_root({"__file__": "<string>"}))

    def test_in_place_reference_creates_button_without_copy(self):
        result = install.perform_install(str(self.source), "in_place", self.backend)
        self.assertEqual(result.mode, "in_place")
        self.assertEqual(result.main_path, str(self.source / "main.py"))
        self.assertEqual(result.installed_root, str(self.source))
        self.assertEqual(result.version, "v1.1.2")
        self.assertEqual(result.shelf_action, "created")
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups.exists())
        managed = self.backend.all_managed()
        self.assertEqual(len(managed), 1)
        self.assertEqual(managed[0]["shelf"], "Polygons")
        self.assertEqual(
            install.parse_main_path_from_command(managed[0]["command"]),
            str(self.source / "main.py"),
        )
        self.assertEqual(managed[0]["image"], str(self.source / "icons" / "materialConvert-32.png"))
        self.assertEqual(self.backend.save_count, 1)

    def test_copy_install_and_source_can_be_deleted(self):
        (self.source / "material_convert" / "__pycache__").mkdir()
        (self.source / "material_convert" / "__pycache__" / "x.pyc").write_bytes(b"cache")
        result = install.perform_install(str(self.source), "copy", self.backend)
        self.assertEqual(result.installed_root, str(self.target))
        self.assertIsNone(result.backup_path)
        for name in ("install.py", "main.py", "VERSION", "README.md", "LICENSE", "material_convert", "config", "docs", "icons"):
            self.assertTrue((self.target / name).exists(), name)
        self.assertFalse((self.target / "material_convert" / "__pycache__").exists())
        self.assertTrue(self.source.exists())
        managed = self.backend.all_managed()
        self.assertEqual(len(managed), 1)
        self.assertEqual(
            install.parse_main_path_from_command(managed[0]["command"]),
            str(self.target / "main.py"),
        )
        self.assertEqual(managed[0]["image"], str(self.target / "icons" / "materialConvert-32.png"))
        shutil.rmtree(str(self.source))
        completed = subprocess.run(
            [sys.executable, "-B", str(self.target / "main.py")],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("STUB_MAIN_OK", completed.stdout)

    def test_existing_button_updated_across_shelves_and_modes_preserve_directories(self):
        old_command = install.build_shelf_command(str(self.tmp / "old" / "main.py"))
        old_name = self.backend.add_button(
            "Custom", old_command, image="old.png", label="materialConvert", source_type="python"
        )
        unrelated_name = self.backend.add_button(
            "Polygons", "print('unrelated user button')", image="user.png", label="Mine"
        )
        first = install.perform_install(str(self.source), "in_place", self.backend)
        self.assertEqual(first.shelf_action, "updated")
        self.assertEqual(first.shelf, "Custom")
        self.assertEqual(first.button, old_name)
        managed = self.backend.all_managed()
        self.assertEqual(len(managed), 1)
        self.assertEqual(managed[0]["name"], old_name)
        self.assertEqual(managed[0]["shelf"], "Custom")
        self.assertEqual(
            install.parse_main_path_from_command(managed[0]["command"]),
            str(self.source / "main.py"),
        )
        unrelated = [
            item for item in self.backend.buttons["Polygons"] if item["name"] == unrelated_name
        ][0]
        self.assertEqual(unrelated["command"], "print('unrelated user button')")
        self.assertEqual(unrelated["image"], "user.png")
        self.assertEqual(unrelated["label"], "Mine")

        second = install.perform_install(str(self.source), "copy", self.backend)
        self.assertEqual(second.shelf_action, "updated")
        self.assertTrue(self.target.is_dir())
        self.assertTrue(self.source.is_dir())
        self.assertFalse(self.backups.exists())
        self.assertEqual(len(self.backend.all_managed()), 1)
        self.assertEqual(
            install.parse_main_path_from_command(self.backend.all_managed()[0]["command"]),
            str(self.target / "main.py"),
        )
        third = install.perform_install(str(self.source), "in_place", self.backend)
        self.assertEqual(third.shelf_action, "updated")
        self.assertTrue(self.target.is_dir())
        self.assertTrue(self.source.is_dir())
        self.assertEqual(len(self.backend.all_managed()), 1)
        self.assertEqual(
            install.parse_main_path_from_command(self.backend.all_managed()[0]["command"]),
            str(self.source / "main.py"),
        )
        self.assertEqual(
            [item["name"] for item in self.backend.buttons["Polygons"]],
            [unrelated_name],
        )

    def test_overwrite_backs_up_complete_old_directory_and_enables_new_config(self):
        install.perform_install(str(self.source), "copy", self.backend)
        (self.target / "config" / "custom_user.json").write_text(
            '{"custom": true}\n', encoding="utf-8"
        )
        (self.target / "README.md").write_text("old customized readme\n", encoding="utf-8")
        first = install.perform_install(str(self.source), "copy", self.backend)
        self.assertTrue(first.backup_path)
        backup1 = Path(first.backup_path)
        self.assertTrue(backup1.is_dir())
        self.assertEqual(backup1.parent, self.backups)
        self.assertEqual(backup1.parent.parent, self.scripts)
        self.assertEqual((backup1 / "config" / "custom_user.json").read_text(encoding="utf-8"), '{"custom": true}\n')
        self.assertEqual((backup1 / "README.md").read_text(encoding="utf-8"), "old customized readme\n")
        self.assertFalse((self.target / "config" / "custom_user.json").exists())
        self.assertEqual(
            (self.target / "config" / "renderers.json").read_text(encoding="utf-8"),
            (self.source / "config" / "renderers.json").read_text(encoding="utf-8"),
        )
        self.assertEqual((self.target / "README.md").read_text(encoding="utf-8"), "# materialConvert stub\n")
        (self.target / "config" / "second_custom.json").write_text("{}\n", encoding="utf-8")
        second = install.perform_install(str(self.source), "copy", self.backend)
        backup2 = Path(second.backup_path)
        self.assertNotEqual(backup1, backup2)
        self.assertTrue(backup1.is_dir() and backup2.is_dir())
        self.assertTrue((backup2 / "config" / "second_custom.json").is_file())
        self.assertEqual(len(self.backend.all_managed()), 1)

    def test_copy_update_preserves_existing_log_history(self):
        install.perform_install(str(self.source), "copy", self.backend)
        history_dir = self.target / "logs" / "LivingRoom_v003"
        history_dir.mkdir(parents=True)
        report = history_dir / "2026-12-29_14-32-08_Conversion_Arnold.md"
        report.write_text("# old conversion report\n", encoding="utf-8")
        nested = self.target / "logs" / "Untitled" / "nested.md"
        nested.parent.mkdir(parents=True)
        nested.write_text("# nested\n", encoding="utf-8")
        old_before = report.read_text(encoding="utf-8")

        result = install.perform_install(str(self.source), "copy", self.backend)
        self.assertTrue(result.backup_path)
        backup = Path(result.backup_path)
        self.assertEqual(
            (backup / "logs" / "LivingRoom_v003" / report.name).read_text(
                encoding="utf-8"),
            old_before,
        )
        self.assertEqual(
            (self.target / "logs" / "LivingRoom_v003" / report.name).read_text(
                encoding="utf-8"),
            old_before,
        )
        self.assertEqual(
            (self.target / "logs" / "Untitled" / "nested.md").read_text(
                encoding="utf-8"),
            "# nested\n",
        )
        self.assertNotIn("logs", install.INSTALL_ENTRIES)

    def test_unknown_destination_is_refused_and_untouched(self):
        self.target.mkdir()
        keep = self.target / "keep.txt"
        keep.write_text("do not touch\n", encoding="utf-8")
        available, reason = install.check_copy_install(
            str(self.source), str(self.target), str(self.backups)
        )
        self.assertFalse(available)
        self.assertIn("not a materialConvert installation", reason)
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "copy", self.backend)
        self.assertEqual(keep.read_text(encoding="utf-8"), "do not touch\n")
        self.assertEqual(sorted(os.listdir(self.target)), ["keep.txt"])
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.backend.all_managed(), [])
        self.assertEqual(self.backend.calls, [])

    def test_unknown_destination_file_is_refused_and_untouched(self):
        self.target.write_text("file not dir\n", encoding="utf-8")
        available, reason = install.check_copy_install(
            str(self.source), str(self.target), str(self.backups)
        )
        self.assertFalse(available)
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "copy", self.backend)
        self.assertEqual(self.target.read_text(encoding="utf-8"), "file not dir\n")
        self.assertEqual(self.backend.all_managed(), [])

    def test_same_path_and_nested_paths_are_refused(self):
        same_source = make_package(self.target, version="v1.1.2")
        available, reason = install.check_copy_install(
            str(same_source), str(self.target), str(self.backups)
        )
        self.assertFalse(available)
        self.assertIn("overlaps", reason)
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(same_source), "copy", self.backend)
        self.assertTrue((self.target / "install.py").is_file())
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.backend.all_managed(), [])

        nested_scripts = self.source / "nested scripts"
        nested_scripts.mkdir()
        nested_target = nested_scripts / "materialConvert"
        available, reason = install.check_copy_install(
            str(self.source), str(nested_target), str(nested_scripts / "materialConvert_backups")
        )
        self.assertFalse(available)
        self.assertIn("overlaps", reason)
        inside_source = self.target / "inner package"
        make_package(inside_source, version="v1.1.2")
        inside_backend = FakeShelfBackend(self.scripts)
        available, reason = install.check_copy_install(
            str(inside_source), str(self.target), str(self.backups)
        )
        self.assertFalse(available)
        self.assertIn("overlaps", reason)
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(inside_source), "copy", inside_backend)
        self.assertTrue((inside_source / "main.py").is_file())
        self.assertFalse(self.backups.exists())

    def test_link_destination_and_link_backup_root_are_refused(self):
        external = self.tmp / "external installation"
        make_package(external, version="v1.1.2")
        keep = external / "keep.txt"
        keep.write_text("external keep\n", encoding="utf-8")
        if not _make_directory_link(self.target, external):
            self.skipTest("cannot create a directory link/junction in this environment")
        self.addCleanup(_remove_link, self.target)
        self.assertTrue(install.path_is_link(str(self.target)))
        available, reason = install.check_copy_install(
            str(self.source), str(self.target), str(self.backups)
        )
        self.assertFalse(available)
        self.assertIn("symbolic link", reason)
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "copy", self.backend)
        self.assertEqual(keep.read_text(encoding="utf-8"), "external keep\n")
        self.assertTrue((external / "main.py").is_file())
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.backend.all_managed(), [])
        _remove_link(self.target)

        external_backups = self.tmp / "external backups"
        external_backups.mkdir()
        if not _make_directory_link(self.backups, external_backups):
            self.skipTest("cannot create a directory link/junction in this environment")
        self.addCleanup(_remove_link, self.backups)
        available, reason = install.check_copy_install(
            str(self.source), str(self.target), str(self.backups)
        )
        self.assertFalse(available)
        self.assertIn("backup", reason.lower())
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "copy", self.backend)
        self.assertFalse(self.target.exists())
        _remove_link(self.backups)
        self.assertTrue(external_backups.is_dir())

    def test_copy_rollback_on_save_failure_leaves_no_partial_install(self):
        self.backend.fail_save_times = 1
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "copy", self.backend)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.backend.all_managed(), [])
        self.assertFalse(self.backups.exists())
        leftovers = [name for name in os.listdir(self.scripts) if name.startswith(".materialConvert-staging-")]
        self.assertEqual(leftovers, [])
        self.assertEqual([name for name in os.listdir(self.scripts) if name == "materialConvert"], [])

    def test_overwrite_rollback_restores_old_files_and_previous_button(self):
        old_command = install.build_shelf_command(str(self.tmp / "old" / "main.py"))
        old_name = self.backend.add_button(
            "Polygons", old_command, image="old.png", label="materialConvert", source_type="python"
        )
        install.perform_install(str(self.source), "copy", self.backend)
        (self.target / "config" / "custom_user.json").write_text(
            '{"keep": "old"}\n', encoding="utf-8"
        )
        self.backend.fail_save_times = 1
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "copy", self.backend)
        self.assertTrue(self.target.is_dir())
        self.assertEqual(
            (self.target / "config" / "custom_user.json").read_text(encoding="utf-8"),
            '{"keep": "old"}\n',
        )
        self.assertFalse(self.backups.exists())
        managed = self.backend.all_managed()
        self.assertEqual(len(managed), 1)
        self.assertEqual(managed[0]["name"], old_name)
        self.assertEqual(
            install.parse_main_path_from_command(managed[0]["command"]),
            str(self.target / "main.py"),
        )
        self.assertEqual(managed[0]["image"], str(self.target / "icons" / "materialConvert-32.png"))
        leftovers = [name for name in os.listdir(self.scripts) if name.startswith(".materialConvert-staging-")]
        self.assertEqual(leftovers, [])

    def test_created_button_rolled_back_when_save_fails(self):
        self.backend.fail_save_times = 1
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "in_place", self.backend)
        self.assertEqual(self.backend.all_managed(), [])
        self.assertTrue(self.source.is_dir())
        self.assertFalse(self.target.exists())

    def test_rollback_update_on_save_failure_restores_previous_command_and_image(self):
        previous_command = "print('previous')"
        previous_name = self.backend.add_button(
            "Custom", previous_command, image="previous.png", source_type="python"
        )
        managed = install.find_managed_buttons(self.backend)
        self.assertEqual(managed, [])  # previous command has no marker
        marked_previous = install.build_shelf_command(str(self.tmp / "previous" / "main.py"))
        self.backend.update_button(previous_name, marked_previous, "marked.png", "python")
        self.backend.fail_save_times = 1
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "in_place", self.backend)
        item = [b for b in self.backend.buttons["Custom"] if b["name"] == previous_name][0]
        self.assertEqual(item["command"], marked_previous)
        self.assertEqual(item["image"], "marked.png")

    def _add_marked_shelf_button(self, command, image="marked.png"):
        return self.backend.add_button(
            "Custom",
            command,
            image=image,
            label="materialConvert",
            annotation="Open materialConvert",
            source_type="python",
        )

    def test_partial_update_failure_restores_button_in_place(self):
        previous_command = install.build_shelf_command(str(self.tmp / "previous" / "main.py"))
        button_name = self._add_marked_shelf_button(previous_command)
        self.backend.partial_update_fail_times = 1
        with self.assertRaises(install.InstallerError) as caught:
            install.perform_install(str(self.source), "in_place", self.backend)
        message = str(caught.exception)
        self.assertIn("partial update failed", message)
        self.assertNotIn("rollback issues", message)
        item = [b for b in self.backend.buttons["Custom"] if b["name"] == button_name][0]
        self.assertEqual(item["command"], previous_command)
        self.assertEqual(item["image"], "marked.png")
        self.assertEqual(item["source_type"], "python")
        self.assertEqual(len(self.backend.all_managed()), 1)
        self.assertEqual(self.backend.calls.count(("update", button_name)), 2)
        self.assertEqual(self.backend.save_count, 1)

    def test_partial_update_failure_restores_button_and_files_in_copy(self):
        previous_command = install.build_shelf_command(str(self.tmp / "previous" / "main.py"))
        button_name = self._add_marked_shelf_button(previous_command)
        self.backend.partial_update_fail_times = 1
        with self.assertRaises(install.InstallerError) as caught:
            install.perform_install(str(self.source), "copy", self.backend)
        message = str(caught.exception)
        self.assertIn("partial update failed", message)
        self.assertNotIn("rollback issues", message)
        item = [b for b in self.backend.buttons["Custom"] if b["name"] == button_name][0]
        self.assertEqual(item["command"], previous_command)
        self.assertEqual(item["image"], "marked.png")
        self.assertEqual(item["source_type"], "python")
        self.assertEqual(len(self.backend.all_managed()), 1)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups.exists())
        leftovers = [name for name in os.listdir(self.scripts) if name.startswith(".materialConvert-staging-")]
        self.assertEqual(leftovers, [])

    def test_partial_update_rollback_failure_is_reported_in_place(self):
        previous_command = install.build_shelf_command(str(self.tmp / "previous" / "main.py"))
        button_name = self._add_marked_shelf_button(previous_command)
        self.backend.partial_update_fail_times = 1
        self.backend.fail_after_partial_update = True
        with self.assertRaises(install.InstallerError) as caught:
            install.perform_install(str(self.source), "in_place", self.backend)
        message = str(caught.exception)
        self.assertIn("partial update failed", message)
        self.assertIn("rollback issues", message)
        self.assertIn("Shelf button rollback failed: update failed", message)
        item = [b for b in self.backend.buttons["Custom"] if b["name"] == button_name][0]
        self.assertEqual(item["command"], install.build_shelf_command(str(self.source / "main.py")))
        self.assertEqual(item["image"], str(self.source / "icons" / "materialConvert-32.png"))
        self.assertEqual(self.backend.save_count, 0)

    def test_partial_update_rollback_failure_is_reported_in_copy(self):
        previous_command = install.build_shelf_command(str(self.tmp / "previous" / "main.py"))
        button_name = self._add_marked_shelf_button(previous_command)
        self.backend.partial_update_fail_times = 1
        self.backend.fail_after_partial_update = True
        with self.assertRaises(install.InstallerError) as caught:
            install.perform_install(str(self.source), "copy", self.backend)
        message = str(caught.exception)
        self.assertIn("partial update failed", message)
        self.assertIn("rollback issues", message)
        self.assertIn("Shelf button rollback failed: update failed", message)
        item = [b for b in self.backend.buttons["Custom"] if b["name"] == button_name][0]
        self.assertEqual(item["command"], install.build_shelf_command(str(self.target / "main.py")))
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups.exists())
        leftovers = [name for name in os.listdir(self.scripts) if name.startswith(".materialConvert-staging-")]
        self.assertEqual(leftovers, [])

    def test_partial_update_rollback_save_failure_is_reported(self):
        previous_command = install.build_shelf_command(str(self.tmp / "previous" / "main.py"))
        button_name = self._add_marked_shelf_button(previous_command)
        self.backend.partial_update_fail_times = 1
        self.backend.fail_save_times = 1
        with self.assertRaises(install.InstallerError) as caught:
            install.perform_install(str(self.source), "in_place", self.backend)
        message = str(caught.exception)
        self.assertIn("partial update failed", message)
        self.assertIn("rollback issues", message)
        self.assertIn("Shelf save after rollback failed: save failed", message)
        item = [b for b in self.backend.buttons["Custom"] if b["name"] == button_name][0]
        self.assertEqual(item["command"], previous_command)
        self.assertEqual(item["image"], "marked.png")

    def test_copy_failure_during_staging_preserves_existing_installation(self):
        install.perform_install(str(self.source), "copy", self.backend)
        keep = self.target / "config" / "old_custom.json"
        keep.write_text("{}\n", encoding="utf-8")
        original_copy = install.copy_install_package

        def failing_copy(source, destination):
            original_copy(source, destination)
            raise install.InstallerError("simulated copy failure")

        with mock.patch.object(install, "copy_install_package", side_effect=failing_copy):
            with self.assertRaises(install.InstallerError):
                install.perform_install(str(self.source), "copy", self.backend)
        self.assertEqual(keep.read_text(encoding="utf-8"), "{}\n")
        self.assertFalse(self.backups.exists())
        self.assertEqual(len(self.backend.all_managed()), 1)
        leftovers = [name for name in os.listdir(self.scripts) if name.startswith(".materialConvert-staging-")]
        self.assertEqual(leftovers, [])

    def test_rollback_failure_is_reported_and_backup_is_kept(self):
        install.perform_install(str(self.source), "copy", self.backend)
        keep = self.target / "config" / "keep.json"
        keep.write_text("{}\n", encoding="utf-8")
        # Remove the managed button so the next overwrite attempts a fresh
        # creation before saving; the injected delete failure then makes the
        # Shelf rollback fail while file rollback still succeeds.
        for shelf in self.backend.shelves:
            self.backend.buttons[shelf] = []
        self.backend.fail_save_times = 1
        self.backend.fail_delete = True
        with self.assertRaises(install.InstallerError) as caught:
            install.perform_install(str(self.source), "copy", self.backend)
        message = str(caught.exception)
        self.assertIn("rollback issues", message)
        self.assertIn("delete failed", message)
        self.assertEqual(keep.read_text(encoding="utf-8"), "{}\n")
        self.assertFalse(self.backups.exists())

    def test_incomplete_source_is_refused_before_changes(self):
        (self.source / "icons" / "materialConvert-32.png").unlink()
        available, reason = install.check_copy_install(
            str(self.source), str(self.target), str(self.backups)
        )
        self.assertFalse(available)
        self.assertIn("incomplete", reason.lower())
        with self.assertRaises(install.InstallerError):
            install.perform_install(str(self.source), "copy", self.backend)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.backend.all_managed(), [])
        self.assertEqual(self.backend.calls, [])

    def test_shelf_state_reports_installed_version_and_location(self):
        first = install.perform_install(str(self.source), "copy", self.backend)
        state = install.shelf_state_info(self.backend)
        self.assertIsNone(state["error"])
        self.assertEqual(state["current"], "Polygons")
        self.assertEqual(len(state["managed"]), 1)
        self.assertEqual(state["managed"][0]["main_path"], first.main_path)
        self.assertEqual(state["managed"][0]["version"], "v1.1.2")
        self.assertEqual(state["managed"][0]["shelf"], "Polygons")

    def test_dropped_callback_exists_and_releases_only_its_own_module_cache(self):
        self.assertTrue(callable(install.onMayaDroppedPythonFile))
        module_name = install.__name__
        saved = sys.modules.get(module_name)
        self.addCleanup(
            lambda: sys.modules.pop(module_name, None)
            if saved is None
            else sys.modules.__setitem__(module_name, saved)
        )
        sys.modules[module_name] = install
        self.assertTrue(install._release_own_module_cache())
        self.assertNotIn(module_name, sys.modules)

        unrelated = ModuleType(module_name)
        sys.modules[module_name] = unrelated
        self.assertFalse(install._release_own_module_cache())
        self.assertIs(sys.modules.get(module_name), unrelated)
        unrelated_extra = ModuleType("mc_unrelated_module_keep")
        sys.modules["mc_unrelated_module_keep"] = unrelated_extra
        self.addCleanup(sys.modules.pop, "mc_unrelated_module_keep", None)
        self.assertIs(sys.modules["mc_unrelated_module_keep"], unrelated_extra)

    def test_dropped_callback_returns_false_and_reports_root_error(self):
        fatal = []
        with mock.patch.object(install, "__file__", str(self.tmp / "missing" / "install.py")), \
                mock.patch.object(install, "_resolve_installer_root", return_value=None), \
                mock.patch.object(install, "_show_fatal", side_effect=lambda message: fatal.append(message)):
            result = install.onMayaDroppedPythonFile(None)
        self.assertIs(result, False)
        self.assertEqual(len(fatal), 1)
        self.assertIn("Could not locate", fatal[0])
        self.assertFalse(self.target.exists())
        self.assertEqual(self.backend.calls, [])


@unittest.skipUnless(QtWidgets is not None and QtCore is not None, "PySide6/PySide2 is not available")
class InstallerDialogTests(InstallerFixture):

    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        super().setUp()
        self.full_stylesheet = install._load_stylesheet(str(self.source))

    def _new_dialog(self, **overrides):
        kwargs = {
            "source_root": str(self.source),
            "version": "v1.1.2",
            "copy_target": str(self.target),
            "backup_root": str(self.backups),
            "copy_available": True,
            "copy_reason": None,
            "shelf_state": {"current": "Polygons", "managed": [], "error": None},
            "existing_copy": None,
            "stylesheet": self.full_stylesheet,
            "parent": None,
        }
        kwargs.update(overrides)
        dialog = install.InstallerDialog(**kwargs)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_dialog_is_english_unselected_and_uses_project_stylesheet(self):
        dialog = self._new_dialog()
        self.assertEqual(dialog.styleSheet(), self.full_stylesheet)
        self.assertEqual(dialog.windowTitle(), "materialConvert Installer v1.1.2")
        self.assertFalse(dialog.in_place_radio.isChecked())
        self.assertFalse(dialog.copy_radio.isChecked())
        self.assertIsNone(dialog.selected_mode())
        self.assertFalse(dialog.install_button.isEnabled())
        self.assertTrue(dialog.copy_radio.isEnabled())
        labels = "\n".join(label.text() for label in dialog.findChildren(QtWidgets.QLabel))
        self.assertIn("v1.1.2", labels)
        self.assertIn(str(self.source / "main.py"), labels)
        self.assertIn(str(self.target / "main.py"), labels)
        self.assertIn("Keep this folder in place", labels)
        self.assertIn("can be deleted", labels)
        self.assertIn("Nothing is written until you confirm", labels)
        dialog.in_place_radio.setChecked(True)
        self.assertTrue(dialog.install_button.isEnabled())
        self.assertEqual(dialog.selected_mode(), "in_place")
        dialog.install_button.click()
        self.assertEqual(int(dialog.result()), int(QtWidgets.QDialog.Accepted))
        self.assertEqual(dialog.selected_mode(), "in_place")

    def test_dialog_cancel_and_close_have_no_selection(self):
        dialog = self._new_dialog()
        dialog.show()
        dialog.in_place_radio.setChecked(True)
        dialog.copy_radio.setChecked(True)
        self.assertEqual(dialog.selected_mode(), "copy")
        dialog.cancel_button.click()
        self.assertEqual(int(dialog.result()), int(QtWidgets.QDialog.Rejected))
        self.assertFalse(self.target.exists())
        self.assertEqual(self.backend.calls, [])
        dialog2 = self._new_dialog()
        dialog2.show()
        dialog2.close()
        self.assertFalse(dialog2.isVisible())
        self.assertFalse(self.target.exists())

    def test_dialog_shows_installed_version_location_and_disables_unknown_copy(self):
        existing = {"kind": "project", "path": str(self.target), "version": "v0.9.0"}
        state = {
            "current": "Polygons",
            "managed": [
                {
                    "shelf": "Custom",
                    "name": "shelfButton9",
                    "main_path": str(self.target / "main.py"),
                    "version": "v0.9.0",
                }
            ],
            "error": None,
        }
        dialog = self._new_dialog(existing_copy=existing, shelf_state=state)
        labels = "\n".join(label.text() for label in dialog.findChildren(QtWidgets.QLabel))
        self.assertIn("Installed copy: v0.9.0", labels)
        self.assertIn(str(self.target), labels)
        self.assertIn("'Custom'", labels)
        self.assertIn("updated in place", labels)
        self.assertFalse(dialog.in_place_radio.isChecked())
        self.assertFalse(dialog.copy_radio.isChecked())

        unknown = {"kind": "unknown", "path": str(self.target), "version": None}
        reason = "The destination folder exists but is not a materialConvert installation"
        dialog2 = self._new_dialog(
            existing_copy=unknown, copy_available=False, copy_reason=reason
        )
        self.assertFalse(dialog2.copy_radio.isEnabled())
        self.assertFalse(dialog2.copy_radio.isChecked())
        note = dialog2.copy_note.text()
        self.assertIn("unavailable", note)
        self.assertIn(reason, note)
        dialog2.copy_radio.click()
        self.assertFalse(dialog2.copy_radio.isChecked())
        self.assertFalse(dialog2.install_button.isEnabled())
        dialog2.in_place_radio.setChecked(True)
        self.assertTrue(dialog2.install_button.isEnabled())

    def _drive_dialog(self, action, delay_ms=20):
        def run():
            widget = QtWidgets.QApplication.activeModalWidget()
            if widget is None or widget.objectName() != "materialConvertInstallerWindow":
                candidates = [
                    w for w in QtWidgets.QApplication.topLevelWidgets()
                    if w.objectName() == "materialConvertInstallerWindow" and w.isVisible()
                ]
                widget = candidates[0] if candidates else None
            if widget is None:
                QtCore.QTimer.singleShot(25, run)
                return
            try:
                action(widget)
            except Exception as exc:  # pragma: no cover - surfaced by assertion
                self._drive_error = exc
                widget.reject()
        self._drive_error = None
        QtCore.QTimer.singleShot(delay_ms, run)

    def _patch_messages(self, question_result=None, info_result=None):
        asked = []
        informed = []

        def fake_question(parent, title, text, buttons=None, default=None):
            asked.append((title, text))
            return QtWidgets.QMessageBox.Yes if question_result is None else question_result

        def fake_information(parent, title, text, *args, **kwargs):
            informed.append((title, text))
            return QtWidgets.QMessageBox.Ok

        patches = [
            mock.patch.object(QtWidgets.QMessageBox, "question", side_effect=fake_question),
            mock.patch.object(QtWidgets.QMessageBox, "information", side_effect=fake_information),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return asked, informed

    def test_launch_cancel_writes_nothing(self):
        asked, informed = self._patch_messages()
        opened = []
        self._drive_dialog(lambda dialog: dialog.cancel_button.click())
        result = install.launch_installer(
            str(self.source),
            backend=self.backend,
            open_main=False,
        )
        self.assertIsNone(result)
        if self._drive_error is not None:
            raise self._drive_error
        self.assertIsNone(result)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(asked, [])
        self.assertEqual(informed, [])
        self.assertEqual(opened, [])

    def test_launch_copy_install_auto_opens_main(self):
        asked, informed = self._patch_messages()
        opened = []
        with mock.patch.object(install, "_open_main_window", side_effect=lambda p: opened.append(p)):
            def action(dialog):
                dialog.copy_radio.setChecked(True)
                dialog.install_button.click()
            self._drive_dialog(action)
            result = install.launch_installer(str(self.source), backend=self.backend, open_main=True)
        if self._drive_error is not None:
            raise self._drive_error
        self.assertIsNotNone(result)
        self.assertEqual(result.mode, "copy")
        self.assertEqual(opened, [str(self.target / "main.py")])
        self.assertTrue(self.target.is_dir())
        self.assertEqual(asked, [])
        self.assertEqual(informed, [])
        self.assertEqual(len(self.backend.all_managed()), 1)

    def test_launch_overwrite_requires_confirmation_and_reports_backup(self):
        install.perform_install(str(self.source), "copy", self.backend)
        (self.target / "config" / "custom_user.json").write_text("{}\n", encoding="utf-8")
        asked, informed = self._patch_messages(
            question_result=QtWidgets.QMessageBox.No
        )
        opened = []
        with mock.patch.object(install, "_open_main_window", side_effect=lambda p: opened.append(p)):
            def action(dialog):
                dialog.copy_radio.setChecked(True)
                dialog.install_button.click()
            self._drive_dialog(action)
            result = install.launch_installer(str(self.source), backend=self.backend, open_main=True)
        if self._drive_error is not None:
            raise self._drive_error
        self.assertIsNone(result)
        self.assertEqual(len(asked), 1)
        title, text = asked[0]
        self.assertIn("overwrite", title.lower())
        self.assertIn(str(self.target), text)
        self.assertIn("v1.1.2", text)
        self.assertIn("custom JSON", text)
        self.assertTrue((self.target / "config" / "custom_user.json").is_file())
        self.assertFalse(self.backups.exists())
        self.assertEqual(opened, [])
        self.assertEqual(informed, [])

        asked, informed = self._patch_messages(
            question_result=QtWidgets.QMessageBox.Yes
        )
        with mock.patch.object(install, "_open_main_window", side_effect=lambda p: opened.append(p)):
            def action2(dialog):
                dialog.copy_radio.setChecked(True)
                dialog.install_button.click()
            self._drive_dialog(action2)
            result2 = install.launch_installer(str(self.source), backend=self.backend, open_main=True)
        if self._drive_error is not None:
            raise self._drive_error
        self.assertIsNotNone(result2)
        self.assertTrue(result2.backup_path)
        backup_path = result2.backup_path
        self.assertTrue(Path(backup_path).is_dir())
        self.assertTrue((Path(backup_path) / "config" / "custom_user.json").is_file())
        self.assertEqual(opened, [str(self.target / "main.py")])
        self.assertEqual(len(informed), 1)
        self.assertIn(backup_path, informed[0][1])
        self.assertFalse((self.target / "config" / "custom_user.json").exists())

    def test_launch_in_place_without_copy(self):
        asked, informed = self._patch_messages()
        opened = []
        with mock.patch.object(install, "_open_main_window", side_effect=lambda p: opened.append(p)):
            def action(dialog):
                dialog.in_place_radio.setChecked(True)
                dialog.install_button.click()
            self._drive_dialog(action)
            result = install.launch_installer(str(self.source), backend=self.backend, open_main=True)
        if self._drive_error is not None:
            raise self._drive_error
        self.assertIsNotNone(result)
        self.assertEqual(result.mode, "in_place")
        self.assertFalse(self.target.exists())
        self.assertEqual(opened, [str(self.source / "main.py")])
        self.assertEqual(self.backend.all_managed()[0]["image"], str(self.source / "icons" / "materialConvert-32.png"))

    def test_dropped_callback_returns_true_for_cancel_and_install(self):
        opened = []
        with mock.patch.object(install, "__file__", str(self.source / "install.py")), \
                mock.patch.object(install, "MayaShelfBackend", side_effect=lambda: self.backend), \
                mock.patch.object(install, "_open_main_window", side_effect=lambda p: opened.append(p)):
            self._drive_dialog(lambda dialog: dialog.cancel_button.click())
            cancelled = install.onMayaDroppedPythonFile(None)
            if self._drive_error is not None:
                raise self._drive_error
            self.assertIs(cancelled, True)
            self.assertFalse(self.target.exists())
            self.assertEqual(self.backend.calls, [])

            def install_copy(dialog):
                dialog.copy_radio.setChecked(True)
                dialog.install_button.click()

            self._drive_dialog(install_copy)
            installed = install.onMayaDroppedPythonFile(None)
            if self._drive_error is not None:
                raise self._drive_error
            self.assertIs(installed, True)
            self.assertTrue((self.target / "main.py").is_file())
            self.assertEqual(opened, [str(self.target / "main.py")])
            self.assertEqual(len(self.backend.all_managed()), 1)


if __name__ == "__main__":
    unittest.main()
