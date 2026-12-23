import importlib
import importlib.util
import os
import sys

_PACKAGE_NAME = "material_convert"
_ROOT_MARKERS = (
    (_PACKAGE_NAME, "__init__.py"),
    (_PACKAGE_NAME, "ui", "main_window.py"),
    (_PACKAGE_NAME, "core", "config", "__init__.py"),
    ("config", "renderers.json"),
    ("config", "material", "common.json"),
)


def _is_project_root(root):
    """Whether *root* contains this project's unique marker files."""
    if not isinstance(root, str) or not root:
        return False
    for parts in _ROOT_MARKERS:
        if not os.path.isfile(os.path.join(root, *parts)):
            return False
    return True


def _resolve_root():
    """Resolve the project root for runpy, legacy exec, and normal imports.

    ``runpy.run_path(..., run_name="__main__")`` and normal imports provide a
    trustworthy ``__file__``.  The legacy ``exec(compile(...))`` snippet may
    omit ``__file__`` or inherit a stale foreign one from the Script Editor
    namespace, so candidates must match the project marker files and fall back
    to the directories already on ``sys.path``.
    """
    candidate = globals().get("__file__")
    if isinstance(candidate, str) and candidate:
        root = os.path.dirname(os.path.abspath(candidate))
        if _is_project_root(root):
            return root

    for entry in list(sys.path):
        if not isinstance(entry, str) or not entry:
            continue
        root = os.path.abspath(entry)
        if _is_project_root(root):
            return root
    return None


def _package_dir(root):
    return os.path.join(root, _PACKAGE_NAME)


def _module_project_root(module):
    """Return this project's material_convert package directory for *module*.

    Modules from a different extracted installation copy belong to this tool
    and may be replaced when a newly dropped package is loaded. Unrelated
    modules that merely share a name, or live outside a valid project root,
    return None and stay protected against eviction.
    """
    path = getattr(module, "__file__", None)
    if not isinstance(path, str) or not path:
        return None
    current = os.path.dirname(os.path.normcase(os.path.realpath(path)))
    while current and current != os.path.dirname(current):
        if os.path.normcase(os.path.basename(current)) == os.path.normcase(_PACKAGE_NAME):
            root = os.path.dirname(current)
            if _is_project_root(root):
                return current
            return None
        current = os.path.dirname(current)
    return None


def _owned_by_package(module, package_dir):
    """Whether *module* physically lives inside this project's package."""
    path = getattr(module, "__file__", None)
    if not isinstance(path, str) or not path:
        return False
    module_path = os.path.normcase(os.path.realpath(path))
    package_path = os.path.normcase(os.path.realpath(package_dir))
    return module_path == package_path or module_path.startswith(package_path + os.sep)


def _foreign_package_modules(package_dir):
    """Return (foreign names, previous material_convert package directories)."""
    foreign = []
    previous_packages = set()
    for name in list(sys.modules):
        if name != _PACKAGE_NAME and not name.startswith(_PACKAGE_NAME + "."):
            continue
        module = sys.modules.get(name)
        if module is None or _owned_by_package(module, package_dir):
            continue
        old_package = _module_project_root(module)
        if old_package is not None and old_package != os.path.normcase(os.path.realpath(package_dir)):
            previous_packages.add(old_package)
            continue
        foreign.append(name)
    return foreign, previous_packages


def _close_previous_ui():
    """Close the previous window before its modules are unloaded.

    Any refusal from ``close_previous`` (for example a busy operation) must
    propagate before unloading so the running session remains intact.
    """
    module = sys.modules.get(_PACKAGE_NAME + ".ui.main_window")
    close_previous = getattr(module, "close_previous", None)
    if callable(close_previous):
        close_previous()


def _unload_own_package(package_dir, previous_packages=()):
    """Remove this project's own package modules and previously loaded copies."""
    package_dirs = [package_dir] + list(previous_packages or ())
    for name in list(sys.modules):
        if name != _PACKAGE_NAME and not name.startswith(_PACKAGE_NAME + "."):
            continue
        module = sys.modules.get(name)
        if module is not None and any(_owned_by_package(module, directory) for directory in package_dirs):
            sys.modules.pop(name, None)


def _load_package(root):
    """Load the package from its absolute path without touching sys.path."""
    package_dir = _package_dir(root)
    init_path = os.path.join(package_dir, "__init__.py")
    spec = importlib.util.spec_from_file_location(
        _PACKAGE_NAME,
        init_path,
        submodule_search_locations=[package_dir],
    )
    if spec is None or spec.loader is None:
        raise ImportError(
            "[materialConvert] could not create import spec for %s" % (init_path,)
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules[_PACKAGE_NAME] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if sys.modules.get(_PACKAGE_NAME) is module:
            sys.modules.pop(_PACKAGE_NAME, None)
        raise
    return module


def _reload_project_package(root):
    """Reload our package while refusing to touch foreign modules."""
    package_dir = _package_dir(root)
    foreign, previous_packages = _foreign_package_modules(package_dir)
    if foreign:
        raise RuntimeError(
            "[materialConvert] refusing unrelated module name collision: %s"
            % ", ".join(sorted(foreign))
        )
    _close_previous_ui()
    _unload_own_package(package_dir, previous_packages)
    _load_package(root)


_ROOT = _resolve_root()
show = None

if _ROOT:
    _reload_project_package(_ROOT)
    show = importlib.import_module(_PACKAGE_NAME + ".ui.main_window").show
else:
    # Not a project module, so the project logger is not available yet: stderr
    # is the only channel that cannot depend on this project being importable.
    sys.stderr.write(
        "[materialConvert] project root not found; run main.py by absolute "
        "path from a complete installation\n"
    )

if __name__ == "__main__" and show is not None:
    show()
