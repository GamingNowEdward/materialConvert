"""Architecture guards for the domain-based ``material_convert.core`` layout.

The AST checks make domain dependencies explicit: configuration is independent,
scene/texture may only depend on configuration, conversion/builder may depend
on configuration and scene, and colorspace may depend on configuration, scene
and texture.  Every domain may use the root logger.  Core must never import the
UI layer, and internal imports stay relative within ``material_convert.core``.

A clean subprocess additionally proves that the pure models / NameDriver and
config loading work without Maya (or Qt) being importable, and that root JSON
configuration resolves to the repository's ``config/`` directory.
"""

import ast
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "material_convert"
CORE_DIR = PACKAGE_DIR / "core"
CORE_MODULE = "material_convert.core"

DOMAINS = ("config", "scene", "texture", "conversion", "builder", "colorspace",
           "reporting")
ALLOWED_DOMAIN_DEPENDENCIES = {
    "config": frozenset(),
    "scene": frozenset({"config"}),
    "texture": frozenset({"config"}),
    "conversion": frozenset({"config", "scene"}),
    "builder": frozenset({"config", "scene"}),
    "colorspace": frozenset({"config", "scene", "texture"}),
    "reporting": frozenset({"conversion", "builder"}),
}
#: Legacy flat layout names: no forwarding modules may remain at these paths.
LEGACY_MODULES = (
    "config_loader.py",
    "config_schema.py",
    "config_validator.py",
    "node_utils.py",
    "prerequisites.py",
    "texture_scanner.py",
    "texture_candidates.py",
    "texture_model.py",
    "filename_match.py",
    "converter.py",
    "bump_reader.py",
    "conversion_rules.py",
    "builder_context.py",
    "material_builder.py",
    "batch_builder.py",
    "results.py",
    "colorspace.py",
    "converters/__init__.py",
    "converters/attribute.py",
    "converters/bump.py",
    "converters/cc.py",
    "converters/displacement.py",
)
FORBIDDEN_TOP_LEVEL = frozenset({"core", "ui", "main", "material_convert"})


def _core_files():
    return sorted(path for path in CORE_DIR.rglob("*.py")
                  if "__pycache__" not in path.parts)


def _domain_for(path):
    rel = path.relative_to(CORE_DIR)
    if len(rel.parts) >= 2 and rel.parts[0] in DOMAINS:
        return rel.parts[0]
    return None


def _package_parts(path):
    """Parts of the Python package containing *path* relative to material_convert."""
    rel = path.relative_to(PACKAGE_DIR)
    if rel.name == "__init__.py":
        return rel.parts[:-1]
    return rel.with_suffix("").parts[:-1]


def _resolve_relative(package_parts, level, module):
    if level <= 0 or level > len(package_parts):
        return None
    base = list(package_parts[:len(package_parts) - (level - 1)])
    if module:
        base.extend(module.split("."))
    return "material_convert." + ".".join(base)


def _import_targets(path):
    """Yield ``(lineno, target, relative)`` for imports and import_module calls."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    package_parts = _package_parts(path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, False
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = _resolve_relative(package_parts, node.level, node.module)
                if base is None:
                    yield node.lineno, None, True
                elif node.module is None:
                    for alias in node.names:
                        name = alias.name
                        yield node.lineno, base if name == "*" else base + "." + name, True
                else:
                    yield node.lineno, base, True
            else:
                yield node.lineno, node.module or "", False
        elif isinstance(node, ast.Call):
            func = node.func
            is_import_module = (
                isinstance(func, ast.Name) and func.id == "import_module"
            ) or (
                isinstance(func, ast.Attribute) and func.attr == "import_module"
            )
            if not is_import_module:
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant) \
                    or not isinstance(node.args[0].value, str):
                yield node.lineno, None, True
                continue
            name = node.args[0].value
            if name.startswith("."):
                level = len(name) - len(name.lstrip("."))
                target = _resolve_relative(package_parts, level, name.lstrip("."))
                yield node.lineno, target, True
            else:
                yield node.lineno, name, False


def _describe(path, lineno, detail):
    rel = path.relative_to(ROOT)
    return f"{rel}:{lineno}: {detail}"


def test_core_internal_imports_are_relative_and_never_import_ui():
    violations = []
    for path in _core_files():
        for lineno, target, relative in _import_targets(path):
            if target is None:
                violations.append(_describe(
                    path, lineno, "unresolvable relative/dynamic import"))
                continue
            root = target.split(".", 1)[0]
            if relative:
                if (target == "material_convert.ui"
                        or target.startswith("material_convert.ui.")):
                    violations.append(_describe(
                        path, lineno, f"core imports UI via relative import: {target}"))
                elif (target != CORE_MODULE
                      and not target.startswith(CORE_MODULE + ".")):
                    violations.append(_describe(
                        path, lineno,
                        f"relative import escapes {CORE_MODULE}: {target}"))
            else:
                if root in FORBIDDEN_TOP_LEVEL:
                    violations.append(_describe(
                        path, lineno,
                        f"forbidden absolute/top-level import: {target}"))
    assert not violations, "\n".join(violations)


def test_core_domain_dependencies_follow_layer_rules():
    violations = []
    for path in _core_files():
        domain = _domain_for(path)
        if domain is None:
            if path != CORE_DIR / "logger.py":
                continue
            domain = "logger"
        allowed = ALLOWED_DOMAIN_DEPENDENCIES.get(domain, frozenset())
        for lineno, target, _relative in _import_targets(path):
            if not target or not (
                target == CORE_MODULE or target.startswith(CORE_MODULE + ".")
            ):
                continue
            parts = target.split(".")
            component = parts[2] if len(parts) > 2 else None
            if component == "logger":
                continue
            if component == domain:
                continue
            if component in allowed:
                continue
            if component in DOMAINS:
                violations.append(_describe(
                    path, lineno,
                    f"domain '{domain}' may not depend on '{component}' "
                    f"(allowed: {sorted(allowed)})"))
            else:
                violations.append(_describe(
                    path, lineno,
                    f"domain '{domain}' imports unknown/legacy core module: {target}"))
    assert not violations, "\n".join(violations)


def test_core_legacy_flat_module_paths_are_removed():
    leftovers = [rel for rel in LEGACY_MODULES if (CORE_DIR / rel).exists()]
    assert not leftovers, (
        "legacy flat core modules must not remain as forwarding shims: "
        + ", ".join(leftovers))


def test_offline_imports_and_config_path_in_clean_subprocess():
    script = r"""
import importlib.abc
import os
import sys

class Blocker(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        root = fullname.split(".", 1)[0]
        if root in {"maya", "PySide2", "PySide6", "shiboken2", "shiboken6"}:
            raise AssertionError("offline import touched " + fullname)
        return None

sys.meta_path.insert(0, Blocker())

import material_convert.core as core
from material_convert.core import ConfigLoader
from material_convert.core.colorspace import NameDriver
from material_convert.core.colorspace.models import DriverStatus, MatchState
from material_convert.core.colorspace.name_driver import NameDriver as DirectNameDriver
from material_convert.core.config.loader import ConfigLoader as Loader
from material_convert.core.config.schema import default_config_dir, run_all
from material_convert.core.texture.scanner import TextureScanner
from material_convert.core.conversion.results import ConversionResult
from material_convert.core.conversion import cc_mapping, cc_parameters
from material_convert.core.builder.results import BuildResult
from material_convert.core.conversion import rules
from material_convert.core.reporting.session import OperationSession
from material_convert.core.reporting.report import build_report_body

assert NameDriver is DirectNameDriver
assert not any(name == "maya" or name.startswith("maya.") for name in sys.modules)
assert not any(name.split(".", 1)[0] in {"PySide2", "PySide6", "shiboken2", "shiboken6"}
               for name in sys.modules)

expected = os.path.normcase(os.path.realpath(os.path.join(os.getcwd(), "config")))
actual = os.path.normcase(os.path.realpath(default_config_dir()))
assert actual == expected, (actual, expected)
assert os.path.isfile(os.path.join(actual, "material", "common.json"))
assert os.path.isfile(os.path.join(actual, "texture_channels.json"))
assert run_all() == []
loader = Loader()
assert loader.get_all_material_configs()
assert loader.get_builder_naming()
assert TextureScanner().channels
assert NameDriver().match("C:/tex/hero_baseColor.png").roles == ["srgb"]
assert DriverStatus.MATCH.value == "MATCH"
assert MatchState.MATCHED.value == "MATCHED"
assert ConversionResult(material="m").material == "m"
assert BuildResult(material="m").material == "m"
assert cc_parameters.PARAM_GAIN == "gain"
assert cc_mapping.encode_value((2.0, 2.0, 2.0), next(
    m for m in Loader().get_cc_target_config("redshift").target_mode_configs[0].params
    if m.parameter == "gain"), None) == 2.0
"""
    result = subprocess.run(
        [sys.executable, "-S", "-c", script],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
