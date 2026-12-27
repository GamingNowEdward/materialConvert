"""Shared parsing and validation for the renderer registry.

The registry in ``config/renderers.json`` is the single source of truth for
valid renderer identifiers and renderer-level policies.  Both the offline
schema and ``ConfigLoader`` consume the normalized definitions from here so
the accepted fields and defaults are defined exactly once.
"""

import json
import os
from dataclasses import dataclass

RENDERER_REGISTRY_FILENAME = "renderers.json"

#: Fields allowed on one renderer entry.
RENDERER_FIELDS = frozenset({"short_name", "alpha_is_luminance", "native",
                             "surface_slot", "displacement_slot", "native_patterns"})

#: Identifiers reserved by existing section formats (``bumpNormal.json`` and
#: ``colorCorrection/common.json`` both use ``common``).
RESERVED_RENDERER_IDS = frozenset({"common"})


@dataclass(frozen=True)
class RendererDefinition:
    renderer: str
    short_name: str
    alpha_is_luminance: bool
    native: bool
    surface_slot: str = "surfaceShader"
    displacement_slot: str = "displacementShader"
    native_patterns: tuple = ()


class _RegistryObject(dict):
    """JSON object that remembers duplicate keys lost by dict construction."""

    __slots__ = ("duplicate_keys",)

    def __init__(self, pairs):
        super().__init__()
        self.duplicate_keys = []
        for key, value in pairs:
            if key in self and key not in self.duplicate_keys:
                self.duplicate_keys.append(key)
            self[key] = value


def _duplicate_key_errors(value, path=""):
    errors = []
    if isinstance(value, _RegistryObject):
        for key in value.duplicate_keys:
            key_path = f"{path}.{key}" if path else key
            errors.append((key_path, f"duplicate JSON key '{key}'"))
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else key
            errors.extend(_duplicate_key_errors(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            errors.extend(_duplicate_key_errors(child, f"{path}[{index}]"))
    return errors


def registry_path(config_dir):
    return os.path.join(config_dir, RENDERER_REGISTRY_FILENAME)


def load_renderer_registry(config_dir):
    """Load ``renderers.json`` and return ``(definitions, errors)``.

    ``errors`` is a list of ``(field_path, message)`` pairs.  The registry is
    rejected atomically: any error returns an empty definition mapping so
    callers cannot publish partial renderer capabilities.
    """
    path = registry_path(config_dir)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle, object_pairs_hook=_RegistryObject)
    except FileNotFoundError:  # noqa: silent-fallback returned as a registry error
        return {}, [("", "file is missing")]
    except Exception as exc:  # noqa: silent-fallback returned as a registry error
        return {}, [("", f"invalid JSON: {exc}")]

    duplicate_errors = _duplicate_key_errors(raw)
    if duplicate_errors:
        return {}, duplicate_errors
    if not isinstance(raw, dict):
        return {}, [("", "top level must be an object")]

    errors = []
    for key in raw:
        if key != "renderers":
            errors.append((key, f"unknown field '{key}'"))
    if "renderers" not in raw:
        errors.append(("renderers", "missing 'renderers' object"))
        return {}, errors
    entries = raw.get("renderers")
    if not isinstance(entries, dict) or not entries:
        errors.append(("renderers", "renderers must be a non-empty object"))
        return {}, errors

    definitions = {}
    for renderer, data in entries.items():
        if not isinstance(renderer, str) or not renderer.strip():
            errors.append(("renderers", "renderer ID must be a non-empty string"))
            continue
        path_prefix = f"renderers.{renderer}"
        if renderer in RESERVED_RENDERER_IDS:
            errors.append((path_prefix, f"renderer ID '{renderer}' is reserved"))
            continue
        if not isinstance(data, dict):
            errors.append((path_prefix, "renderer entry must be an object"))
            continue
        for field in data:
            if field not in RENDERER_FIELDS:
                errors.append((f"{path_prefix}.{field}", f"unknown field '{field}'"))

        short_name = data.get("short_name", renderer)
        if "short_name" in data and (
                not isinstance(short_name, str) or not short_name.strip()):
            errors.append((f"{path_prefix}.short_name",
                           "short_name must be a non-empty string"))
            short_name = renderer

        alpha = data.get("alpha_is_luminance", True)
        if "alpha_is_luminance" in data and not isinstance(alpha, bool):
            errors.append((f"{path_prefix}.alpha_is_luminance",
                           "alpha_is_luminance must be a boolean"))
            alpha = True

        native = data.get("native", False)
        if "native" in data and not isinstance(native, bool):
            errors.append((f"{path_prefix}.native", "native must be a boolean"))
            native = False

        surface = data.get("surface_slot", "surfaceShader")
        displacement = data.get("displacement_slot", "displacementShader")
        for field, value in (("surface_slot", surface), ("displacement_slot", displacement)):
            if not isinstance(value, str) or not value.isidentifier():
                errors.append((f"{path_prefix}.{field}", "expected a simple attribute name"))
        if surface == displacement or surface == "displacementShader" or displacement == "surfaceShader":
            errors.append((path_prefix, "incompatible shading engine slots"))
        patterns = data.get("native_patterns", [])
        if (not isinstance(patterns, list)
                or any(not isinstance(p, str) or not p.isidentifier() for p in patterns)
                or len(set(patterns)) != len(patterns)):
            errors.append((f"{path_prefix}.native_patterns", "expected unique node type names"))
            patterns = []
        definitions[renderer] = RendererDefinition(
            renderer=renderer,
            short_name=short_name,
            alpha_is_luminance=alpha,
            native=native,
            surface_slot=surface,
            displacement_slot=displacement,
            native_patterns=tuple(patterns),
        )

    if errors:
        return {}, errors
    return definitions, []
