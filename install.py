"""Standalone materialConvert installer for Maya 2024.

Drag this file into the Maya viewport (or execute it in Maya's Python
environment).  It shows an English confirmation dialog that offers two
installation modes:

* In-place reference: the Shelf button launches ``main.py`` in this package
  folder; no files are copied.
* Copy installation: the package is copied next to Maya's user scripts folder
  and the Shelf button launches that copy.

Nothing is written until the user confirms.  The installer manages one Shelf
button identified by a stable command marker across all shelves.
"""
from __future__ import annotations

import ast
import datetime
import importlib.util
import json
import os
import re
import runpy
import shutil
import stat
import sys
import traceback
import uuid

try:
    from PySide2 import QtCore, QtWidgets
except ImportError:
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:
        QtCore = None
        QtWidgets = None

SHELF_MARKER = "# materialConvert managed shelf button v1"
BUTTON_LABEL = "materialConvert"
BUTTON_ANNOTATION = "Open materialConvert"
COPY_DIR_NAME = "materialConvert"
BACKUP_DIR_NAME = "materialConvert_backups"
ICON_RELATIVE = ("icons", "materialConvert-32.png")
VERSION_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")
PROJECT_MARKERS = (
    ("material_convert", "__init__.py"),
    ("material_convert", "ui", "main_window.py"),
    ("material_convert", "core", "config", "__init__.py"),
    ("config", "renderers.json"),
    ("config", "material", "common.json"),
)
INSTALL_ENTRIES = (
    "install.py",
    "main.py",
    "VERSION",
    "README.md",
    "LICENSE",
    "material_convert",
    "config",
    "docs",
    "icons",
)
EXCLUDED_DIR_NAMES = {
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
EXCLUDED_FILE_SUFFIXES = (".pyc", ".pyo")


class InstallerError(Exception):
    """An expected installer failure with a user-facing message."""


def read_version(root):
    """Return the validated VERSION token (for example ``v1.1.2``)."""
    path = os.path.join(root, "VERSION")
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            version = handle.read().strip()
    except OSError as exc:
        raise InstallerError("Cannot read VERSION in %s: %s" % (root, exc))
    if not VERSION_RE.match(version):
        raise InstallerError(
            "Invalid VERSION value %r in %s; expected vMAJOR.MINOR.PATCH." % (version, path)
        )
    return version


def is_project_root(root):
    """Whether *root* contains the materialConvert project marker files."""
    if not isinstance(root, str) or not root:
        return False
    if not os.path.isdir(root):
        return False
    for parts in PROJECT_MARKERS:
        if not os.path.isfile(os.path.join(root, *parts)):
            return False
    return True


def is_installer_root(root):
    """Whether *root* is a complete package folder containing install.py."""
    if not is_project_root(root):
        return False
    for name in INSTALL_ENTRIES:
        if not os.path.lexists(os.path.join(root, name)):
            return False
    return os.path.isfile(os.path.join(root, "install.py")) and os.path.isfile(
        os.path.join(root, "main.py")
    ) and os.path.isfile(os.path.join(root, *ICON_RELATIVE))


def path_is_link(path):
    """Whether *path* itself is a symbolic link, junction or reparse point."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(info.st_mode):
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(flag and attributes & flag)


def _canonical(path):
    return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))


def _paths_overlap(first, second):
    """Whether two paths are equal or one is nested inside the other."""
    left = _canonical(first)
    right = _canonical(second)
    if left == right:
        return True
    try:
        common = os.path.commonpath([left, right])
    except ValueError:
        return False
    return common in (left, right)


def copy_target_path(backend):
    """Return the absolute copy-install destination for *backend*."""
    script_dir = os.path.normpath(os.path.abspath(backend.user_script_dir()))
    return os.path.join(script_dir, COPY_DIR_NAME)


def backup_root_path(copy_target):
    """Return the sibling folder that receives old installation backups."""
    return os.path.join(os.path.dirname(os.path.abspath(copy_target)), BACKUP_DIR_NAME)


def existing_installation_info(path):
    """Describe *path* as an existing installation or an unknown folder."""
    if not path:
        return None
    if path_is_link(path):
        return {"kind": "link", "path": path, "version": None}
    if not os.path.lexists(path):
        return None
    if not os.path.isdir(path):
        return {"kind": "other", "path": path, "version": None}
    if not is_project_root(path):
        return {"kind": "unknown", "path": path, "version": None}
    try:
        version = read_version(path)
    except InstallerError:
        version = None
    return {"kind": "project", "path": path, "version": version}


def check_copy_install(source_root, copy_target, backup_root=None):
    """Return ``(available, reason)`` for installing a copy to *copy_target*."""
    source_root = os.path.abspath(source_root)
    copy_target = os.path.abspath(copy_target)
    if backup_root is None:
        backup_root = backup_root_path(copy_target)
    backup_root = os.path.abspath(backup_root)
    if not is_installer_root(source_root):
        return False, "The installer package folder is incomplete: %s" % (source_root,)
    if path_is_link(copy_target):
        return (
            False,
            "The destination is a symbolic link, junction or reparse point. "
            "It will not be modified: %s" % (copy_target,),
        )
    if _paths_overlap(source_root, copy_target):
        return (
            False,
            "The destination overlaps the installer package folder. "
            "Choose a different Maya user script folder and run install.py again.",
        )
    parent = os.path.dirname(copy_target)
    if not os.path.isdir(parent):
        return False, "The Maya user script folder does not exist: %s" % (parent,)
    if os.path.lexists(copy_target):
        if not os.path.isdir(copy_target):
            return False, "The destination exists and is not a folder; refusing to replace it: %s" % (
                copy_target,
            )
        if not is_project_root(copy_target):
            return (
                False,
                "The destination folder exists but is not a materialConvert installation; "
                "refusing to overwrite it: %s" % (copy_target,),
            )
    if path_is_link(backup_root):
        return (
            False,
            "The backup path is a symbolic link, junction or reparse point; "
            "refusing to use it: %s" % (backup_root,),
        )
    if os.path.lexists(backup_root) and not os.path.isdir(backup_root):
        return (
            False,
            "The backup path exists and is not a folder; cannot back up an existing installation: %s"
            % (backup_root,),
        )
    return True, None


def build_shelf_command(main_path):
    """Build the Python Shelf command with a stable first-line marker."""
    path_literal = json.dumps(os.path.abspath(main_path), ensure_ascii=True)
    return '%s\nimport runpy\nrunpy.run_path(%s, run_name="__main__")' % (
        SHELF_MARKER,
        path_literal,
    )


def is_managed_command(command):
    """Whether a Shelf button command carries this installer's marker line."""
    if not isinstance(command, str):
        return False
    return any(line.strip() == SHELF_MARKER for line in command.splitlines())


def parse_main_path_from_command(command):
    """Extract the Python main.py path from a managed Shelf command."""
    if not isinstance(command, str):
        return None
    match = re.search(
        r"runpy\.run_path\(\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')\s*,"
        r"\s*run_name\s*=\s*[\"']__main__[\"']\s*\)",
        command,
    )
    if not match:
        return None
    literal = match.group(1)
    try:
        if literal.startswith('"'):
            value = json.loads(literal)
        else:
            value = ast.literal_eval(literal)
    except (ValueError, SyntaxError):
        return None
    if not isinstance(value, str) or not value:
        return None
    return value


class MayaShelfBackend:
    """Adapter over maya.cmds and maya.mel used by the installer."""

    def __init__(self):
        import maya.cmds as cmds
        import maya.mel as mel

        self.cmds = cmds
        self.mel = mel

    def user_script_dir(self):
        value = self.cmds.internalVar(userScriptDir=True)
        if not isinstance(value, str) or not value:
            raise InstallerError("Maya did not report its user script folder.")
        return os.path.normpath(os.path.abspath(value))

    def _shelf_top(self):
        top = self.mel.eval("$tmpVar=$gShelfTopLevel;")
        if not isinstance(top, str) or not top:
            raise InstallerError("Maya did not return the Shelf top-level control.")
        return top

    def current_shelf(self):
        shelf = self.cmds.tabLayout(self._shelf_top(), q=True, selectTab=True)
        if not isinstance(shelf, str) or not shelf:
            raise InstallerError("No current Shelf is selected in Maya.")
        return shelf

    def list_shelves(self):
        shelves = self.cmds.tabLayout(self._shelf_top(), q=True, childArray=True)
        return list(shelves or [])

    def list_buttons(self, shelf):
        buttons = []
        children = self.cmds.shelfLayout(shelf, q=True, childArray=True) or []
        for name in children:
            try:
                command = self.cmds.shelfButton(name, q=True, command=True)
            except Exception:
                continue
            entry = {"name": name, "shelf": shelf, "command": command or ""}
            for key, flag in (
                ("image", "image"),
                ("label", "label"),
                ("annotation", "annotation"),
                ("source_type", "sourceType"),
            ):
                try:
                    entry[key] = self.cmds.shelfButton(name, q=True, **{flag: True}) or ""
                except Exception:
                    entry[key] = ""
            buttons.append(entry)
        return buttons

    def create_button(self, shelf, command, image, label, annotation):
        return self.cmds.shelfButton(
            parent=shelf,
            label=label,
            annotation=annotation,
            image=image,
            command=command,
            sourceType="python",
        )

    def update_button(self, name, command, image, source_type="python"):
        self.cmds.shelfButton(
            name,
            e=True,
            command=command,
            image=image,
            sourceType=source_type or "python",
        )

    def delete_button(self, name):
        self.cmds.deleteUI(name)

    def save_shelves(self):
        result = self.mel.eval("saveAllShelves $gShelfTopLevel;")
        if result in (0, "0", False):
            raise InstallerError("Maya refused to save the Shelf layout.")


def find_managed_buttons(backend):
    """List managed Shelf buttons across every shelf, in shelf order."""
    found = []
    for shelf in backend.list_shelves():
        for button in backend.list_buttons(shelf):
            if is_managed_command(button.get("command", "")):
                item = dict(button)
                item["shelf"] = shelf
                found.append(item)
    return found


def shelf_state_info(backend):
    """Gather read-only Shelf information for the installer dialog."""
    try:
        current = backend.current_shelf()
    except Exception as exc:
        return {"current": None, "managed": [], "error": str(exc)}
    try:
        managed = find_managed_buttons(backend)
    except Exception as exc:
        return {"current": current, "managed": [], "error": str(exc)}
    details = []
    for button in managed:
        main_path = parse_main_path_from_command(button.get("command", ""))
        root = os.path.dirname(main_path) if main_path else None
        info = existing_installation_info(root) if root else None
        version = info.get("version") if isinstance(info, dict) else None
        if version is None and root and is_project_root(root):
            try:
                version = read_version(root)
            except InstallerError:
                version = None
        details.append(
            {
                "shelf": button.get("shelf"),
                "name": button.get("name"),
                "main_path": main_path,
                "version": version,
            }
        )
    return {"current": current, "managed": details, "error": None}


def _apply_shelf_change(backend, command, image):
    managed = find_managed_buttons(backend)
    if managed:
        button = managed[0]
        previous = {
            "command": button.get("command", ""),
            "image": button.get("image", ""),
            "source_type": button.get("source_type") or "python",
        }
        change = {
            "kind": "updated",
            "shelf": button.get("shelf"),
            "name": button["name"],
            "previous": previous,
        }
        try:
            backend.update_button(button["name"], command, image, "python")
        except Exception as exc:
            rollback_errors = _rollback_shelf_change(backend, change)
            detail = str(exc)
            if rollback_errors:
                detail = "%s; rollback issues: %s" % (
                    detail,
                    "; ".join(rollback_errors),
                )
            raise InstallerError("Could not update the Shelf button: %s" % (detail,))
        return change
    shelf = backend.current_shelf()
    name = backend.create_button(shelf, command, image, BUTTON_LABEL, BUTTON_ANNOTATION)
    return {"kind": "created", "shelf": shelf, "name": name}


def _rollback_shelf_change(backend, change):
    """Best-effort restore of a Shelf change; returns a list of errors."""
    errors = []
    if not change:
        return errors
    restore_failed = False
    try:
        if change["kind"] == "created":
            backend.delete_button(change["name"])
        elif change["kind"] == "updated":
            previous = change["previous"]
            backend.update_button(
                change["name"],
                previous.get("command", ""),
                previous.get("image", ""),
                previous.get("source_type") or "python",
            )
    except Exception as exc:
        restore_failed = True
        errors.append("Shelf button rollback failed: %s" % (exc,))
    if not restore_failed:
        try:
            backend.save_shelves()
        except Exception as exc:
            errors.append("Shelf save after rollback failed: %s" % (exc,))
    return errors


def _rollback_files(copy_target, backup_dest, backup_root, backup_root_created, target_created):
    """Restore the copy target after a failed installation; returns errors."""
    errors = []
    if target_created:
        try:
            if path_is_link(copy_target):
                raise InstallerError("Refusing to remove link at copy target during rollback.")
            if os.path.lexists(copy_target):
                shutil.rmtree(copy_target)
        except Exception as exc:
            errors.append("Could not remove new installation: %s" % (exc,))
    if backup_dest and os.path.lexists(backup_dest):
        if os.path.lexists(copy_target):
            errors.append(
                "Previous installation backup remains at %s because the copy target is occupied."
                % (backup_dest,)
            )
        else:
            try:
                os.rename(backup_dest, copy_target)
            except Exception as exc:
                errors.append(
                    "Could not restore previous installation from %s: %s" % (backup_dest, exc)
                )
    if backup_root_created and backup_root and os.path.isdir(backup_root):
        try:
            os.rmdir(backup_root)
        except OSError:
            pass
    return errors


def _copy_directory(source, destination):
    if path_is_link(source):
        raise InstallerError("Refusing to copy symbolic link or junction: %s" % (source,))
    os.mkdir(destination)
    for name in sorted(os.listdir(source)):
        if name in EXCLUDED_DIR_NAMES:
            continue
        source_child = os.path.join(source, name)
        destination_child = os.path.join(destination, name)
        if path_is_link(source_child):
            raise InstallerError("Refusing to copy symbolic link or junction: %s" % (source_child,))
        info = os.lstat(source_child)
        if stat.S_ISDIR(info.st_mode):
            _copy_directory(source_child, destination_child)
        elif stat.S_ISREG(info.st_mode):
            if name.lower().endswith(EXCLUDED_FILE_SUFFIXES):
                continue
            shutil.copy2(source_child, destination_child)
        else:
            raise InstallerError("Refusing to copy unsupported entry: %s" % (source_child,))


def copy_install_package(source_root, destination):
    """Copy the release package whitelist from *source_root* into *destination*."""
    source_root = os.path.abspath(source_root)
    destination = os.path.abspath(destination)
    if path_is_link(source_root):
        raise InstallerError("Refusing to copy from a symbolic link or junction: %s" % (source_root,))
    if os.path.lexists(destination):
        raise InstallerError("Staging destination already exists: %s" % (destination,))
    os.mkdir(destination)
    for name in INSTALL_ENTRIES:
        source_item = os.path.join(source_root, name)
        destination_item = os.path.join(destination, name)
        if not os.path.lexists(source_item):
            raise InstallerError("Incomplete materialConvert package; missing %s." % (name,))
        if path_is_link(source_item):
            raise InstallerError("Refusing to copy symbolic link or junction: %s" % (source_item,))
        info = os.lstat(source_item)
        if stat.S_ISDIR(info.st_mode):
            _copy_directory(source_item, destination_item)
        elif stat.S_ISREG(info.st_mode):
            if name.lower().endswith(EXCLUDED_FILE_SUFFIXES):
                continue
            shutil.copy2(source_item, destination_item)
        else:
            raise InstallerError("Refusing to copy unsupported package entry: %s" % (source_item,))


def _unique_backup_destination(backup_root):
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    for _index in range(1000):
        candidate = os.path.join(
            backup_root,
            "materialConvert-%s-%s" % (stamp, uuid.uuid4().hex[:8]),
        )
        if not os.path.lexists(candidate) and not path_is_link(candidate):
            return candidate
    raise InstallerError("Could not allocate a unique backup folder under %s." % (backup_root,))


def _safe_remove_tree(path):
    if path_is_link(path):
        raise InstallerError("Refusing to remove symbolic link or junction: %s" % (path,))
    if os.path.lexists(path):
        shutil.rmtree(path)


def _preserve_history_logs(backup_dest, copy_target):
    """Copy the previous installation's logs/ history into the new copy."""
    source_logs = os.path.join(backup_dest, "logs")
    if not os.path.lexists(source_logs):
        return
    if path_is_link(source_logs):
        raise InstallerError(
            "Refusing to preserve linked history logs: %s" % (source_logs,))
    if not os.path.isdir(source_logs):
        raise InstallerError(
            "Previous history logs path is not a folder: %s" % (source_logs,))
    target_logs = os.path.join(copy_target, "logs")
    if path_is_link(target_logs):
        raise InstallerError(
            "Refusing to write history logs through a link: %s" % (target_logs,))
    _merge_history_tree(source_logs, target_logs)


def _merge_history_tree(source_dir, target_dir):
    if path_is_link(target_dir):
        raise InstallerError(
            "Refusing to write history logs through a link: %s" % (target_dir,))
    if not os.path.isdir(target_dir):
        os.mkdir(target_dir)
    for entry in sorted(os.listdir(source_dir)):
        source_item = os.path.join(source_dir, entry)
        target_item = os.path.join(target_dir, entry)
        if path_is_link(source_item):
            raise InstallerError(
                "Refusing to preserve linked history log entry: %s" % (source_item,))
        info = os.lstat(source_item)
        if stat.S_ISDIR(info.st_mode):
            _merge_history_tree(source_item, target_item)
        elif stat.S_ISREG(info.st_mode):
            if os.path.lexists(target_item) and path_is_link(target_item):
                raise InstallerError(
                    "Refusing to overwrite linked history log: %s" % (target_item,))
            shutil.copy2(source_item, target_item)
        else:
            raise InstallerError(
                "Refusing to preserve unsupported history log entry: %s"
                % (source_item,))


class InstallResult:
    """Successful installation summary."""

    def __init__(
        self,
        mode,
        version,
        source_root,
        installed_root,
        main_path,
        image_path,
        copy_target,
        backup_path=None,
        shelf=None,
        button=None,
        shelf_action=None,
    ):
        self.mode = mode
        self.version = version
        self.source_root = source_root
        self.installed_root = installed_root
        self.main_path = main_path
        self.image_path = image_path
        self.copy_target = copy_target
        self.backup_path = backup_path
        self.shelf = shelf
        self.button = button
        self.shelf_action = shelf_action


def perform_install(source_root, mode, backend, copy_target=None, backup_root=None):
    """Install in *mode* (``in_place`` or ``copy``) with transactional rollback."""
    if mode not in ("in_place", "copy"):
        raise InstallerError("Unknown installation mode: %r" % (mode,))
    source_root = os.path.abspath(source_root)
    if not is_installer_root(source_root):
        raise InstallerError("The installer package folder is incomplete: %s" % (source_root,))
    version = read_version(source_root)
    try:
        resolved_target = copy_target_path(backend)
    except Exception as exc:
        raise InstallerError("Cannot determine Maya's user script folder: %s" % (exc,))
    if copy_target is None:
        copy_target = resolved_target
    else:
        copy_target = os.path.abspath(copy_target)
    if backup_root is None:
        backup_root = backup_root_path(copy_target)
    else:
        backup_root = os.path.abspath(backup_root)

    if mode == "in_place":
        main_path = os.path.join(source_root, "main.py")
        image_path = os.path.join(source_root, *ICON_RELATIVE)
        if not os.path.isfile(main_path):
            raise InstallerError("main.py is missing from the installer package.")
        if not os.path.isfile(image_path):
            raise InstallerError("Shelf icon is missing from the installer package: %s" % (image_path,))
        shelf_change = _apply_shelf_change(
            backend, build_shelf_command(main_path), image_path
        )
        try:
            backend.save_shelves()
        except Exception as exc:
            rollback_errors = _rollback_shelf_change(backend, shelf_change)
            detail = "; ".join([str(exc)] + rollback_errors)
            raise InstallerError("Could not save the Shelf layout: %s" % (detail,))
        return InstallResult(
            mode="in_place",
            version=version,
            source_root=source_root,
            installed_root=source_root,
            main_path=main_path,
            image_path=image_path,
            copy_target=copy_target,
            backup_path=None,
            shelf=shelf_change.get("shelf"),
            button=shelf_change.get("name"),
            shelf_action=shelf_change.get("kind"),
        )

    available, reason = check_copy_install(source_root, copy_target, backup_root)
    if not available:
        raise InstallerError(reason)
    existing = existing_installation_info(copy_target)
    existing_project = bool(existing and existing.get("kind") == "project")
    backup_dest = None
    backup_root_created = False
    target_created = False
    shelf_change = None
    parent = os.path.dirname(copy_target)
    staging = os.path.join(parent, ".materialConvert-staging-%s" % (uuid.uuid4().hex,))
    try:
        copy_install_package(source_root, staging)
        if not os.path.isfile(os.path.join(staging, "main.py")):
            raise InstallerError("Copied package is missing main.py.")
        if not os.path.isfile(os.path.join(staging, *ICON_RELATIVE)):
            raise InstallerError("Copied package is missing the Shelf icon.")
        if existing_project:
            if not os.path.isdir(backup_root):
                if os.path.lexists(backup_root):
                    raise InstallerError("Backup path is not a directory: %s" % (backup_root,))
                os.mkdir(backup_root)
                backup_root_created = True
            if path_is_link(backup_root):
                raise InstallerError("Backup folder is a link; refusing to use it: %s" % (backup_root,))
            backup_dest = _unique_backup_destination(backup_root)
            try:
                os.rename(copy_target, backup_dest)
            except Exception as exc:
                raise InstallerError(
                    "Could not move the existing installation into the backup folder: %s" % (exc,)
                )
        try:
            os.rename(staging, copy_target)
        except Exception as exc:
            raise InstallerError(
                "Could not place the new installation at %s: %s" % (copy_target, exc)
            )
        target_created = True
        if existing_project and backup_dest:
            _preserve_history_logs(backup_dest, copy_target)
        target_main = os.path.join(copy_target, "main.py")
        target_image = os.path.join(copy_target, *ICON_RELATIVE)
        shelf_change = _apply_shelf_change(
            backend, build_shelf_command(target_main), target_image
        )
        backend.save_shelves()
        return InstallResult(
            mode="copy",
            version=version,
            source_root=source_root,
            installed_root=copy_target,
            main_path=target_main,
            image_path=target_image,
            copy_target=copy_target,
            backup_path=backup_dest,
            shelf=shelf_change.get("shelf"),
            button=shelf_change.get("name"),
            shelf_action=shelf_change.get("kind"),
        )
    except Exception as exc:
        rollback_errors = []
        rollback_errors.extend(_rollback_shelf_change(backend, shelf_change))
        rollback_errors.extend(
            _rollback_files(
                copy_target,
                backup_dest,
                backup_root,
                backup_root_created,
                target_created,
            )
        )
        try:
            _safe_remove_tree(staging)
        except Exception as staging_exc:
            rollback_errors.append("Could not remove staging folder: %s" % (staging_exc,))
        if rollback_errors:
            raise InstallerError(
                "%s; rollback issues: %s" % (exc, "; ".join(rollback_errors))
            )
        raise InstallerError(str(exc))


def _load_stylesheet(source_root):
    path = os.path.join(source_root, "material_convert", "ui", "styles.py")
    if not os.path.isfile(path):
        raise InstallerError("Cannot find the UI stylesheet: %s" % (path,))
    try:
        spec = importlib.util.spec_from_file_location("_materialconvert_installer_styles", path)
        if spec is None or spec.loader is None:
            raise InstallerError("Cannot load the UI stylesheet: %s" % (path,))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.FULL_STYLESHEET
    except InstallerError:
        raise
    except Exception as exc:
        raise InstallerError("Cannot read the UI stylesheet: %s" % (exc,))


def _require_qt():
    if QtWidgets is None or QtCore is None:
        raise InstallerError("PySide2 or PySide6 is required to show the installer window.")
    return QtCore, QtWidgets


def _maya_parent(QtWidgetsModule):
    app = QtWidgetsModule.QApplication.instance()
    if app is None:
        return None
    for widget in app.topLevelWidgets():
        try:
            if widget.objectName() == "MayaWindow":
                return widget
        except Exception:
            continue
    return None


def _format_installed_copy(existing):
    if existing is None:
        return "No existing copy installation."
    if existing["kind"] == "project":
        version = existing.get("version") or "unknown version"
        return "Installed copy: %s at %s" % (version, existing["path"])
    if existing["kind"] == "link":
        return "Destination is a symbolic link or junction: %s" % (existing["path"],)
    if existing["kind"] == "other":
        return "Destination exists and is not a folder: %s" % (existing["path"],)
    return "Destination exists and is not a materialConvert installation: %s" % (existing["path"],)


def _format_shelf_status(shelf_state):
    if shelf_state.get("error"):
        return "Shelf status unavailable: %s" % (shelf_state["error"],)
    current = shelf_state.get("current") or "(none)"
    managed = shelf_state.get("managed") or []
    if not managed:
        return (
            "No materialConvert Shelf button found; a new button will be created on "
            "the current Shelf '%s'." % (current,)
        )
    lines = []
    for item in managed:
        main_path = item.get("main_path") or "unknown launch path"
        version = item.get("version") or "unknown version"
        lines.append(
            "Shelf button on '%s' launches %s (%s); it will be updated in place."
            % (item.get("shelf"), main_path, version)
        )
    if len(managed) > 1:
        lines.append("Multiple managed buttons were found; only the first is updated.")
    return "\n".join(lines)


_DialogBase = QtWidgets.QDialog if QtWidgets is not None else object


class InstallerDialog(_DialogBase):
    """English installer window styled with material_convert/ui/styles.py."""

    def __init__(
        self,
        source_root,
        version,
        copy_target,
        backup_root,
        copy_available,
        copy_reason,
        shelf_state,
        existing_copy,
        stylesheet=None,
        parent=None,
    ):
        _require_qt()
        if parent is None:
            parent = _maya_parent(QtWidgets)
        super().__init__(parent)
        self.source_root = os.path.abspath(source_root)
        self.version = version
        self.copy_target = os.path.abspath(copy_target)
        self.backup_root = os.path.abspath(backup_root)
        self.copy_available = bool(copy_available)
        self.copy_reason = copy_reason
        self.shelf_state = dict(shelf_state)
        self.existing_copy = existing_copy
        self._mode = None
        self.setObjectName("materialConvertInstallerWindow")
        self.setWindowTitle("materialConvert Installer %s" % version)
        self.setMinimumWidth(760)
        self._build_ui()
        self._apply_style(stylesheet or _load_stylesheet(self.source_root))

    def _selectable(self):
        return QtCore.Qt.TextSelectableByMouse

    def _build_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        title = QtWidgets.QLabel(
            "<b>materialConvert Installer</b><br>Version: %s" % (self.version,)
        )
        title.setTextInteractionFlags(self._selectable())
        layout.addWidget(title)

        info_group = QtWidgets.QGroupBox("Package and current installation")
        info_layout = QtWidgets.QVBoxLayout(info_group)
        info_layout.setSpacing(6)
        package_text = "Installer package location: %s" % (self.source_root,)
        copy_text = _format_installed_copy(self.existing_copy)
        if self.existing_copy is None:
            copy_text += " (%s)" % (self.copy_target,)
        shelf_text = _format_shelf_status(self.shelf_state)
        for text in (package_text, copy_text, shelf_text):
            label = QtWidgets.QLabel(text)
            label.setWordWrap(True)
            label.setTextInteractionFlags(self._selectable())
            info_layout.addWidget(label)
        layout.addWidget(info_group)

        options_group = QtWidgets.QGroupBox("Choose how to install")
        options_layout = QtWidgets.QVBoxLayout(options_group)
        options_layout.setSpacing(8)

        self.in_place_radio = QtWidgets.QRadioButton(
            "In-place reference (no files are copied)"
        )
        self.in_place_radio.setAutoExclusive(True)
        options_layout.addWidget(self.in_place_radio)
        in_place_path = os.path.join(self.source_root, "main.py")
        in_place_note = QtWidgets.QLabel(
            "Shelf button launches: %s\n"
            "Keep this folder in place. If you move or rename it, drag install.py "
            "into Maya again to repair the Shelf button." % (in_place_path,)
        )
        in_place_note.setWordWrap(True)
        in_place_note.setTextInteractionFlags(self._selectable())
        in_place_note.setContentsMargins(24, 0, 0, 0)
        options_layout.addWidget(in_place_note)

        self.copy_radio = QtWidgets.QRadioButton("Copy installation")
        self.copy_radio.setAutoExclusive(True)
        options_layout.addWidget(self.copy_radio)
        copy_main = os.path.join(self.copy_target, "main.py")
        copy_note_text = (
            "Shelf button launches: %s\n"
            "After installation the extracted source folder can be deleted."
            % (copy_main,)
        )
        if not self.copy_available:
            copy_note_text += "\nCopy installation is unavailable: %s" % (
                self.copy_reason,
            )
            self.copy_radio.setEnabled(False)
        self.copy_note = QtWidgets.QLabel(copy_note_text)
        self.copy_note.setWordWrap(True)
        self.copy_note.setTextInteractionFlags(self._selectable())
        self.copy_note.setContentsMargins(24, 0, 0, 0)
        options_layout.addWidget(self.copy_note)
        layout.addWidget(options_group)

        note = QtWidgets.QLabel(
            "Nothing is written until you confirm. Cancel or closing this window "
            "leaves files and the Shelf unchanged."
        )
        note.setWordWrap(True)
        layout.addWidget(note)

        button_row = QtWidgets.QHBoxLayout()
        button_row.addStretch(1)
        self.cancel_button = QtWidgets.QPushButton("Cancel")
        self.cancel_button.setObjectName("closeBtn")
        self.cancel_button.setAutoDefault(False)
        self.install_button = QtWidgets.QPushButton("Install")
        self.install_button.setObjectName("convertBtn")
        self.install_button.setAutoDefault(False)
        self.install_button.setEnabled(False)
        button_row.addWidget(self.cancel_button)
        button_row.addWidget(self.install_button)
        layout.addLayout(button_row)

        self.in_place_radio.setChecked(False)
        self.copy_radio.setChecked(False)
        self.in_place_radio.toggled.connect(self._on_mode_toggled)
        self.copy_radio.toggled.connect(self._on_mode_toggled)
        self.install_button.clicked.connect(self._on_install_clicked)
        self.cancel_button.clicked.connect(self.reject)

    def _on_mode_toggled(self, _checked):
        self._mode = self.selected_mode()
        self.install_button.setEnabled(self._mode is not None)

    def _on_install_clicked(self):
        mode = self.selected_mode()
        if mode is None:
            return
        self._mode = mode
        self.accept()

    def selected_mode(self):
        if self.in_place_radio.isChecked():
            return "in_place"
        if self.copy_radio.isChecked():
            return "copy"
        return None

    def _apply_style(self, stylesheet):
        self.setStyleSheet(stylesheet)


def _exec_dialog(dialog):
    if hasattr(dialog, "exec_"):
        return dialog.exec_()
    return dialog.exec()


def _open_main_window(main_path):
    runpy.run_path(main_path, run_name="__main__")


def launch_installer(source_root, backend=None, parent=None, open_main=True, outcome=None):
    """Show the installer dialog and perform a confirmed installation."""
    if isinstance(outcome, dict):
        outcome["status"] = "error"
        outcome["result"] = None
    source_root = os.path.abspath(source_root)
    try:
        _require_qt()
        version = read_version(source_root)
        backend = backend if backend is not None else MayaShelfBackend()
        copy_target = copy_target_path(backend)
        backup_root = backup_root_path(copy_target)
        copy_available, copy_reason = check_copy_install(
            source_root, copy_target, backup_root
        )
        existing_copy = existing_installation_info(copy_target)
        shelf_state = shelf_state_info(backend)
        stylesheet = _load_stylesheet(source_root)
    except Exception as exc:
        _show_error_dialog(
            QtWidgets,
            parent,
            "materialConvert Installer Error",
            "The installer could not start:\n%s" % (exc,),
        )
        return None
    parent_widget = parent or _maya_parent(QtWidgets)
    dialog = InstallerDialog(
        source_root=source_root,
        version=version,
        copy_target=copy_target,
        backup_root=backup_root,
        copy_available=copy_available,
        copy_reason=copy_reason,
        shelf_state=shelf_state,
        existing_copy=existing_copy,
        stylesheet=stylesheet,
        parent=parent_widget,
    )
    if _exec_dialog(dialog) != QtWidgets.QDialog.Accepted:
        if isinstance(outcome, dict):
            outcome["status"] = "cancelled"
        return None
    mode = dialog.selected_mode()
    if mode is None:
        if isinstance(outcome, dict):
            outcome["status"] = "cancelled"
        return None
    existing_now = existing_installation_info(copy_target) if mode == "copy" else None
    if mode == "copy" and existing_now and existing_now.get("kind") == "project":
        old_version = existing_now.get("version") or "unknown version"
        message = (
            "An existing materialConvert installation was found at:\n%s\nVersion: %s\n\n"
            "Before installing %s, the complete existing folder (including custom JSON "
            "configuration) will be backed up under:\n%s\n\n"
            "Continue and replace the existing installation?"
            % (
                existing_now["path"],
                old_version,
                version,
                backup_root,
            )
        )
        answer = QtWidgets.QMessageBox.question(
            parent_widget,
            "materialConvert overwrite confirmation",
            message,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        if answer != QtWidgets.QMessageBox.Yes:
            if isinstance(outcome, dict):
                outcome["status"] = "cancelled"
            return None
    try:
        result = perform_install(source_root, mode, backend)
    except Exception as exc:
        _show_error_dialog(
            QtWidgets,
            parent_widget,
            "materialConvert installation failed",
            "materialConvert was not installed.\n\n%s" % (exc,),
        )
        return None
    if isinstance(outcome, dict):
        outcome["status"] = "installed"
        outcome["result"] = result
    if result.backup_path:
        QtWidgets.QMessageBox.information(
            parent_widget,
            "materialConvert installation complete",
            "materialConvert %s was installed at:\n%s\n\n"
            "The previous installation and its custom configuration were backed up to:\n%s"
            % (result.version, result.installed_root, result.backup_path),
        )
    if open_main:
        try:
            _open_main_window(result.main_path)
        except Exception as exc:
            _show_error_dialog(
                QtWidgets,
                parent_widget,
                "materialConvert startup failed",
                "materialConvert %s was installed, but the main window failed to open:\n%s\n\n"
                "Use the Shelf button or run main.py manually." % (result.version, exc),
            )
    return result


def _show_error_dialog(QtWidgetsModule, parent, title, message):
    if QtWidgetsModule is None:
        sys.stderr.write("[materialConvert installer] %s: %s\n" % (title, message))
        return
    try:
        QtWidgetsModule.QMessageBox.critical(parent, title, message)
    except Exception:
        sys.stderr.write("[materialConvert installer] %s: %s\n" % (title, message))


def _candidate_root_from_path(path_value):
    if not isinstance(path_value, str) or not path_value:
        return None
    if path_value.startswith("<") and path_value.endswith(">"):
        return None
    file_path = os.path.abspath(path_value)
    candidate = os.path.dirname(file_path)
    if is_installer_root(candidate):
        return candidate
    return None


def _resolve_installer_root(scope):
    """Find the package folder for drag/drop, runpy, or exec execution."""
    if isinstance(scope, dict):
        found = _candidate_root_from_path(scope.get("__file__"))
        if found:
            return found
    try:
        frame = sys._getframe(1)
    except ValueError:
        frame = None
    while frame is not None:
        try:
            filename = frame.f_code.co_filename
        except Exception:
            filename = None
        found = _candidate_root_from_path(filename)
        if found:
            return found
        frame = frame.f_back
    return None


def _show_fatal(message):
    text = "materialConvert Installer Error:\n%s" % (message,)
    if QtWidgets is not None:
        try:
            QtWidgets.QMessageBox.critical(None, "materialConvert Installer Error", text)
            return text
        except Exception:
            pass
    sys.stderr.write("[materialConvert installer] %s\n" % (message,))
    return text


def _release_own_module_cache():
    """Remove only this exact module from sys.modules after a Maya drop call.

    Maya's executeDroppedPythonFile imports the dropped file by its base name
    (``install`` for this file) and does not clear that cached module after
    the callback returns.  Releasing only our own module object lets a later
    drag of another extracted ``install.py`` execute the new file instead of
    the stale module, without touching any unrelated module in sys.modules.
    """
    module_name = __name__
    if not isinstance(module_name, str) or module_name == "__main__":
        return False
    cached = sys.modules.get(module_name)
    if cached is None:
        return False
    if getattr(cached, "__dict__", None) is globals():
        sys.modules.pop(module_name, None)
        return True
    return False


def onMayaDroppedPythonFile(obj=None):
    """Maya drag-and-drop callback invoked by executeDroppedPythonFile.

    Returns True when the installer flow completed normally (including a user
    cancel) and False when the package root could not be resolved or an
    installer operation failed unexpectedly.
    """
    outcome = {"status": "error", "result": None}
    try:
        installer_root = _resolve_installer_root(globals())
        if installer_root is None:
            raise InstallerError(
                "Could not locate the extracted materialConvert package folder. "
                "Drag install.py directly from the extracted materialConvert folder."
            )
        launch_installer(installer_root, outcome=outcome)
    except Exception as exc:
        outcome["status"] = "error"
        _show_fatal("%s\n\n%s" % (exc, traceback.format_exc()))
    finally:
        _release_own_module_cache()
    return outcome.get("status") in ("installed", "cancelled")


if __name__ == "__main__":
    try:
        _installer_root = _resolve_installer_root(globals())
        if _installer_root is None:
            raise InstallerError(
                "Could not locate the extracted materialConvert package folder. "
                "Drag install.py directly from the extracted materialConvert folder."
            )
        launch_installer(_installer_root)
    except Exception as _installer_exc:
        _show_fatal("%s\n\n%s" % (_installer_exc, traceback.format_exc()))
