"""Offline structural validation of the JSON configuration.

Runs before any Maya node exists, so a broken config (wrong type, missing
required field, dangling cross reference, duplicate ``node_type``) is reported
with its filename and field path instead of surfacing later as a ``KeyError`` or
a silently overwritten renderer definition.

This module is pure Python (no Maya import) and is unit-tested by the CI suite.
"""

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

from .cc_encoding import CC_DERIVED_ENCODING_TYPES, CC_ENCODING_TYPES
from .renderer_registry import (RENDERER_REGISTRY_FILENAME,
                                load_renderer_registry)


@dataclass
class ConfigIssue:
    filename: str
    field_path: str
    level: str
    message: str

    def as_text(self):
        location = f"{self.filename}:{self.field_path}" if self.field_path else self.filename
        return f"{location}: {self.message}"


def default_config_dir():
    return str(Path(__file__).resolve().parents[3] / "config")


def _load_json(path, issues):
    filename = os.path.basename(path)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:  # noqa: silent-fallback reported as a ConfigIssue
        issues.append(ConfigIssue(filename, "", "ERROR", "file is missing"))
    except Exception as exc:  # noqa: silent-fallback reported as a ConfigIssue
        issues.append(ConfigIssue(filename, "", "ERROR", f"invalid JSON: {exc}"))
    return None


def _require_string(filename, path, data, field, issues):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        issues.append(ConfigIssue(filename, f"{path}.{field}".strip("."), "ERROR",
                                  f"missing or empty string for '{field}'"))
        return False
    return True


# --------------------------------------------------------------------------- #
# Material configs
# --------------------------------------------------------------------------- #

def _positive_finite(value):
    return _finite_number(value) and float(value) > 0


def _validate_emission_scale_spec(raw, error):
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if not _positive_finite(raw):
            error("emission_scale", "emission_scale must be a positive finite number")
        return
    if not isinstance(raw, dict):
        error("emission_scale",
              "emission_scale must be a positive finite number or an object")
        return
    kind = raw.get("kind")
    if kind not in ("number", "switch"):
        error("emission_scale.kind",
              "emission_scale object must declare kind 'number' or 'switch'")
        return
    allowed = {"kind", "node", "node_type", "attribute", "default"}
    if kind == "switch":
        allowed.update(("when_true", "when_false"))
    for key in raw:
        if key not in allowed:
            error(f"emission_scale.{key}",
                  f"unknown field '{key}' for {kind} emission_scale")
    for field in ("node", "node_type", "attribute"):
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            error(f"emission_scale.{field}",
                  f"emission_scale requires a non-empty '{field}' string")
    if kind == "number":
        if "default" not in raw:
            error("emission_scale.default",
                  "number emission_scale requires a validated default divisor")
        elif not _positive_finite(raw["default"]):
            error("emission_scale.default",
                  "default must be a positive finite number")
        return
    for field in ("when_true", "when_false", "default"):
        if field not in raw:
            error(f"emission_scale.{field}",
                  f"switch emission_scale requires '{field}'")
        elif not _positive_finite(raw[field]):
            error(f"emission_scale.{field}",
                  f"{field} must be a positive finite number")
    values = (raw.get("when_true"), raw.get("when_false"), raw.get("default"))
    if all(_positive_finite(value) for value in values):
        if not any(math.isclose(float(values[2]), float(value), rel_tol=0.0,
                                abs_tol=1e-12)
                   for value in values[:2]):
            error("emission_scale.default",
                  "switch emission_scale default must equal when_true or when_false")


def validate_conversion_rules(filename, raw, common):
    """Check opt-in conversion rules both offline and before loading a material."""
    material = raw.get("material", {})
    if not isinstance(material, dict):
        return []
    issues = []

    def error(path, message):
        issues.append(ConfigIssue(filename, "material." + path, "ERROR", message))

    displacement = raw.get("displacement")
    if isinstance(displacement, dict) and "vector_inputs" in displacement:
        vectors = displacement["vector_inputs"]
        if (not isinstance(vectors, list)
                or any(not isinstance(v, str) or not v.isidentifier() for v in vectors)
                or len(set(vectors)) != len(vectors)):
            issues.append(ConfigIssue(filename, "displacement.vector_inputs", "ERROR",
                                      "expected unique vector input attribute names"))

    if "emission_scale" in material:
        _validate_emission_scale_spec(material["emission_scale"], error)

    def names(items, path):
        if not isinstance(items, list):
            error(path, "must be an array")
            return
        seen = set()
        for i, name in enumerate(items):
            key = f"{path}[{i}]"
            if not isinstance(name, str) or not name.strip():
                error(key, "expected a nonempty common attribute name")
            elif name in seen:
                error(key, f"duplicate attribute '{name}'")
            else:
                seen.add(name)
                yield key, name

    groups = {k: v for k, v in common.items() if isinstance(v, dict)}
    known = {attr for group in groups.values() for attr in group}
    mapped = {k for section, data in raw.items()
              if section != "material" and isinstance(data, dict)
              for k, v in data.items() if isinstance(v, str) and v.strip()}
    warning_key = "emission_weight_connection_warning"
    if warning_key in material:
        if not isinstance(material[warning_key], str) or not material[warning_key].strip():
            error(warning_key, "expected a nonempty warning message")
        if "emissionWeight" not in mapped:
            error(warning_key, "requires a mapped emissionWeight")
    if "metallic_model" in material:
        model = material["metallic_model"]
        plugs = {"mode_attr", "model_attr", "energy_attr", "face", "edge", "exponent"}
        numbers = {"mode_value", "model_value", "energy_value", "f0", "split",
                   "dielectric_power", "metal_power", "mixed_power"}
        if not isinstance(model, dict):
            error("metallic_model", "expected an object")
        else:
            for key in sorted(set(model) - plugs - numbers):
                error("metallic_model." + key, "unknown field")
            used = set()
            for key in sorted(plugs):
                value = model.get(key)
                if not isinstance(value, str) or not value.isidentifier() or value in used:
                    error("metallic_model." + key, "expected a distinct native attribute")
                else:
                    used.add(value)
            for key in sorted(numbers):
                value = model.get(key)
                if type(value) not in (int, float) or not math.isfinite(value):
                    error("metallic_model." + key, "expected a finite number")
                elif key in ("split", "f0") and not 0 <= value <= 1:
                    error("metallic_model." + key, "expected a value in [0,1]")
                elif key.endswith("_power") and value <= 0:
                    error("metallic_model." + key, "expected a positive exponent")
                elif key in ("mode_value", "model_value") and type(value) is not int:
                    error("metallic_model." + key, "expected an integer mode")
            if model.get("metal_power") == model.get("dielectric_power"):
                error("metallic_model", "metal and dielectric powers must differ")
            if not {"baseColor", "baseColorWeight"} <= mapped or "metallic" in mapped:
                error("metallic_model", "requires baseColor and baseColorWeight without direct metallic")
    pairs = common.get("color_weight_pairs", [])
    if not isinstance(pairs, list):
        pairs = []
    folded = set()
    for path, color in names(material.get("fold_weight", []), "fold_weight"):
        matches = [p[1] for p in pairs if isinstance(p, list) and len(p) == 2
                   and p[0] == color and isinstance(p[1], str)]
        if color not in known or len(matches) != 1 or matches[0] not in known:
            error(path, f"'{color}' needs one declared color_weight_pairs entry in common.json")
            continue
        weight = matches[0]
        if color not in mapped or weight in mapped:
            error(path, f"folding requires a mapped '{color}' and an unmapped '{weight}'")
        if weight in folded:
            error(path, f"duplicate folded weight '{weight}'")
        folded.add(weight)

    limits = material.get("limitations", [])
    if not isinstance(limits, list):
        error("limitations", "must be an array")
        return issues
    channels = set()
    for i, rule in enumerate(limits):
        path = f"limitations[{i}]"
        if not isinstance(rule, dict):
            error(path, "expected an object")
            continue
        channel = rule.get("channel")
        if not isinstance(channel, str) or channel not in groups:
            error(path + ".channel", "expected a channel group declared in common.json")
            continue
        if channel in channels:
            error(path + ".channel", f"duplicate limitation for '{channel}'")
        channels.add(channel)
        active = rule.get("active_when")
        if not isinstance(active, str) or active not in known or active not in mapped:
            error(path + ".active_when", "expected a mapped common attribute")
        _require_string(filename, "material." + path, rule, "message", issues)
        attrs = rule.get("attributes")
        if attrs == []:
            error(path + ".attributes", "expected at least one limited attribute")
        for key, attr in names(attrs, path + ".attributes"):
            if attr not in groups[channel]:
                error(key, f"'{attr}' is not part of '{channel}' in common.json")
            elif attr in mapped or attr in folded:
                error(key, f"'{attr}' is already mapped or folded")
    return issues


def _schema_renderer_registry(config_dir, issues):
    definitions, errors = load_renderer_registry(config_dir)
    for field_path, message in errors:
        issues.append(ConfigIssue(RENDERER_REGISTRY_FILENAME, field_path,
                                  "ERROR", message))
    return definitions, not errors


def validate_material_files(config_dir=None, issues=None, registry=None):
    """Validate every ``config/material/*.json`` file (structure + duplicates)."""
    config_dir = config_dir or default_config_dir()
    issues = issues if issues is not None else []
    if registry is None:
        registry = _schema_renderer_registry(config_dir, issues)
    renderer_definitions, registry_ok = registry
    mat_dir = os.path.join(config_dir, "material")
    if not os.path.isdir(mat_dir):
        issues.append(ConfigIssue("config/material", "", "ERROR",
                                  f"material config directory is missing: {mat_dir}"))
        return issues

    seen_node_types = {}
    common = _load_json(os.path.join(mat_dir, "common.json"), issues)
    for filename in sorted(os.listdir(mat_dir)):
        if not filename.endswith(".json") or filename == "common.json":
            continue
        raw = _load_json(os.path.join(mat_dir, filename), issues)
        if raw is None:
            continue
        if not isinstance(raw, dict):
            issues.append(ConfigIssue(filename, "", "ERROR", "top level must be an object"))
            continue

        material = raw.get("material")
        if not isinstance(material, dict):
            issues.append(ConfigIssue(filename, "material", "ERROR",
                                      "missing 'material' object"))
            continue

        for field in ("node_type", "uiPanel_display_name", "renderer"):
            _require_string(filename, "material", material, field, issues)

        renderer = material.get("renderer")
        if registry_ok and isinstance(renderer, str) and renderer.strip():
            if renderer not in renderer_definitions:
                issues.append(ConfigIssue(
                    filename, "material.renderer", "ERROR",
                    f"unknown renderer '{renderer}' "
                    f"(not declared in {RENDERER_REGISTRY_FILENAME})"))
            elif renderer_definitions[renderer].native:
                issues.append(ConfigIssue(
                    filename, "material.renderer", "ERROR",
                    f"native renderer group '{renderer}' cannot be used "
                    f"by a material"))

        plugin = material.get("plugin", "")
        if plugin is not None and not isinstance(plugin, str):
            issues.append(ConfigIssue(filename, "material.plugin", "ERROR",
                                      "plugin must be a string"))

        invert = material.get("invert")
        if invert is not None and not isinstance(invert, dict):
            issues.append(ConfigIssue(filename, "material.invert", "ERROR",
                                      "invert must be an object"))
        if isinstance(common, dict):
            issues.extend(validate_conversion_rules(filename, raw, common))

        node_type = material.get("node_type")
        if isinstance(node_type, str) and node_type:
            if node_type in seen_node_types:
                issues.append(ConfigIssue(
                    filename, "material.node_type", "ERROR",
                    f"duplicate node_type '{node_type}' "
                    f"(already defined in {seen_node_types[node_type]})"))
            else:
                seen_node_types[node_type] = filename

        for section_name, section_data in raw.items():
            if section_name == "material":
                continue
            if not isinstance(section_data, dict):
                issues.append(ConfigIssue(
                    filename, section_name, "ERROR",
                    "section must be an object of attribute mappings"))
                continue
            _validate_material_section(filename, section_name, section_data, issues)

    return issues


def _validate_material_section(filename, section_name, section_data, issues):
    for key, value in section_data.items():
        path = f"{section_name}.{key}"
        if section_name == "displacement" and key == "vector_inputs":
            continue  # Checked by validate_conversion_rules before publication.
        if key == "prerequisites":
            if not isinstance(value, dict):
                issues.append(ConfigIssue(filename, path, "ERROR",
                                          "prerequisites must be an object"))
                continue
            for attr_name, spec in value.items():
                _validate_prerequisite(filename, f"{path}.{attr_name}", spec, issues)
            continue

        if not isinstance(value, str):
            issues.append(ConfigIssue(filename, path, "ERROR",
                                      "attribute mapping must be a string"))


def _validate_prerequisite(filename, path, spec, issues):
    if not isinstance(spec, dict):
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "prerequisite must be an object"))
        return
    attribute = spec.get("attribute")
    if not isinstance(attribute, str) or not attribute:
        issues.append(ConfigIssue(filename, f"{path}.attribute", "ERROR",
                                  "missing attribute name"))
    if "value" not in spec:
        issues.append(ConfigIssue(filename, f"{path}.value", "ERROR", "missing value"))


# --------------------------------------------------------------------------- #
# Renderer configs (bumpNormal.json / colorCorrection/)
# --------------------------------------------------------------------------- #

CC_PARAMETER_FIELDS = frozenset({"type", "neutral", "combine"})
CC_NODE_FIELDS = frozenset({
    "node_type", "renderer", "plugin", "default_target",
    "input", "input_mask", "output", "output_roles", "target_modes", "modes",
})
CC_MODE_FIELDS = frozenset({"id", "when", "unsupported_reason", "params"})
CC_CONDITION_FIELDS = frozenset({"attribute", "value"})
CC_MAPPING_FIELDS = frozenset({
    "parameter", "attribute", "encoding", "algorithm",
    "fixed_pivot", "range", "period", "center", "writable",
    "accepts", "derived", "target_only",
})
CC_ACCEPTS_FIELDS = frozenset({"range", "values", "requires"})
CC_DERIVED_FIELDS = frozenset({
    "parameter", "attribute", "encoding", "range", "value",
})
CC_PARAMETER_TYPES = frozenset({"rgb", "float"})
CC_COMBINES = frozenset({"multiply", "add", "single"})
CC_DERIVED_ENCODINGS = frozenset(CC_DERIVED_ENCODING_TYPES)
CC_ALGORITHMS = {
    "contrast": frozenset({"linear", "power"}),
    "saturation": frozenset({"hsv_scale", "midpoint_scale", "unknown"}),
    "hue": frozenset({"hsv_rotation", "unknown"}),
}


def validate_renderer_files(config_dir=None, issues=None, registry=None):
    config_dir = config_dir or default_config_dir()
    issues = issues if issues is not None else []
    if registry is None:
        registry = _schema_renderer_registry(config_dir, issues)
    renderer_definitions, registry_ok = registry
    _validate_bump_normal(os.path.join(config_dir, "bumpNormal.json"), issues,
                          renderer_definitions if registry_ok else None)
    validate_color_correction_files(
        config_dir, issues,
        renderer_definitions=renderer_definitions if registry_ok else None)
    return issues


def _renderer_entries(raw, filename, issues, renderer_definitions):
    for renderer, data in raw.items():
        if renderer == "common":
            continue
        if renderer_definitions is not None and renderer not in renderer_definitions:
            issues.append(ConfigIssue(filename, renderer, "ERROR",
                                      f"unknown renderer '{renderer}'"))
        if not isinstance(data, dict):
            issues.append(ConfigIssue(filename, renderer, "ERROR",
                                      "renderer section must be an object"))
            continue
        yield renderer, data


def _validate_bump_normal(path, issues, renderer_definitions=None):
    filename = "bumpNormal.json"
    raw = _load_json(path, issues)
    if raw is None:
        return
    if not isinstance(raw, dict):
        issues.append(ConfigIssue(filename, "", "ERROR", "top level must be an object"))
        return

    common = raw.get("common", {})
    if not isinstance(common, dict):
        issues.append(ConfigIssue(filename, "common", "ERROR", "common must be an object"))

    for renderer, data in _renderer_entries(raw, filename, issues,
                                             renderer_definitions):
        for section in ("bump", "normal"):
            section_data = data.get(section)
            if section_data is None:
                continue
            if not isinstance(section_data, dict):
                issues.append(ConfigIssue(filename, f"{renderer}.{section}", "ERROR",
                                          "section must be an object"))
                continue
            _validate_bn_section(filename, f"{renderer}.{section}", section_data, issues)


def _validate_bn_section(filename, path, data, issues):
    is_material_attr = data.get("is_material_attribute", False)
    if not isinstance(is_material_attr, bool):
        issues.append(ConfigIssue(filename, f"{path}.is_material_attribute", "ERROR",
                                  "must be a boolean"))

    if not is_material_attr:
        for field in ("node_type", "input", "output"):
            _require_string(filename, path, data, field, issues)

    for field in ("node_type", "input", "output", "scale", "file_source",
                  "is_normal", "path"):
        if field in data and not isinstance(data[field], str):
            issues.append(ConfigIssue(filename, f"{path}.{field}", "ERROR",
                                      f"{field} must be a string"))

    has_switch = bool(data.get("is_normal"))
    has_value = "is_normal_value" in data
    if has_switch != has_value:
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "is_normal and is_normal_value must be declared together"))

    switch_value = data.get("is_normal_value")
    if has_value and not isinstance(switch_value, (int, float, str, list, tuple)):
        issues.append(ConfigIssue(filename, f"{path}.is_normal_value", "ERROR",
                                  "must be a scalar or a list of scalars"))
    if isinstance(switch_value, (list, tuple)) and not switch_value:
        issues.append(ConfigIssue(filename, f"{path}.is_normal_value", "ERROR",
                                  "must not be an empty list"))

    spaces = data.get("normal_space")
    if spaces is not None:
        if not isinstance(spaces, dict) or not spaces:
            issues.append(ConfigIssue(filename, f"{path}.normal_space", "ERROR",
                                      "must be a non-empty {space: value} object"))
        else:
            allowed = (list(switch_value) if isinstance(switch_value, (list, tuple))
                       else [switch_value])
            for space, value in spaces.items():
                if not isinstance(space, str) or not space:
                    issues.append(ConfigIssue(filename, f"{path}.normal_space", "ERROR",
                                              "space names must be non-empty strings"))
                elif value not in allowed:
                    issues.append(ConfigIssue(
                        filename, f"{path}.normal_space.{space}", "ERROR",
                        f"value {value!r} is not part of is_normal_value {allowed!r}"))

    extras = data.get("extra_nodes")
    if extras is not None:
        if not isinstance(extras, list):
            issues.append(ConfigIssue(filename, f"{path}.extra_nodes", "ERROR",
                                      "must be a list"))
        else:
            for index, extra in enumerate(extras):
                extra_path = f"{path}.extra_nodes[{index}]"
                if not isinstance(extra, dict):
                    issues.append(ConfigIssue(filename, extra_path, "ERROR",
                                              "must be an object"))
                    continue
                for field in ("node_type", "path"):
                    _require_string(filename, extra_path, extra, field, issues)
                for field in ("output", "scale", "file_source"):
                    if field in extra and not isinstance(extra[field], str):
                        issues.append(ConfigIssue(filename, f"{extra_path}.{field}", "ERROR",
                                                  f"{field} must be a string"))


def _finite_number(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _check_unknown_fields(filename, path, data, allowed, issues):
    for key in data:
        if key not in allowed:
            field_path = f"{path}.{key}" if path else key
            issues.append(ConfigIssue(filename, field_path, "ERROR",
                                      f"unknown field '{key}'"))


def _canonical_switch_value(value):
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    return float(value)


def _validate_cc_common(raw, issues):
    filename = "common.json"
    params = {}
    if not isinstance(raw, dict):
        issues.append(ConfigIssue(filename, "", "ERROR", "top level must be an object"))
        return params
    _check_unknown_fields(filename, "", raw, frozenset({"parameters"}), issues)
    parameters = raw.get("parameters")
    if not isinstance(parameters, dict):
        issues.append(ConfigIssue(filename, "parameters", "ERROR",
                                  "missing or invalid 'parameters' object"))
        return params

    for name, spec in parameters.items():
        path = f"parameters.{name}"
        if not isinstance(name, str) or not name.strip():
            issues.append(ConfigIssue(filename, path, "ERROR",
                                      "parameter name must be a non-empty string"))
            continue
        if not isinstance(spec, dict):
            issues.append(ConfigIssue(filename, path, "ERROR", "parameter must be an object"))
            continue
        _check_unknown_fields(filename, path, spec, CC_PARAMETER_FIELDS, issues)

        param_type = spec.get("type")
        if param_type not in CC_PARAMETER_TYPES:
            issues.append(ConfigIssue(filename, f"{path}.type", "ERROR",
                                      f"invalid parameter type {param_type!r}"))

        combine = spec.get("combine")
        if combine not in CC_COMBINES:
            issues.append(ConfigIssue(filename, f"{path}.combine", "ERROR",
                                      f"invalid combine {combine!r}"))
        elif param_type in CC_PARAMETER_TYPES:
            if param_type == "rgb" and combine not in ("multiply", "add"):
                issues.append(ConfigIssue(filename, f"{path}.combine", "ERROR",
                                          "rgb parameters require combine 'multiply' or 'add'"))
            elif param_type == "float" and combine != "single":
                issues.append(ConfigIssue(filename, f"{path}.combine", "ERROR",
                                          "float parameters require combine 'single'"))

        if "neutral" not in spec:
            issues.append(ConfigIssue(filename, f"{path}.neutral", "ERROR",
                                      "missing neutral value"))
        else:
            neutral = spec["neutral"]
            if param_type == "rgb":
                if not (isinstance(neutral, (list, tuple)) and len(neutral) == 3
                        and all(_finite_number(v) for v in neutral)):
                    issues.append(ConfigIssue(filename, f"{path}.neutral", "ERROR",
                                              "rgb neutral must be three finite numbers"))
            elif param_type == "float":
                if neutral is None:
                    if name != "contrast_pivot":
                        issues.append(ConfigIssue(filename, f"{path}.neutral", "ERROR",
                                                  "neutral may only be null for contrast_pivot"))
                elif not _finite_number(neutral):
                    issues.append(ConfigIssue(filename, f"{path}.neutral", "ERROR",
                                              "float neutral must be a finite number"))

        params[name] = {
            "type": param_type,
            "combine": combine,
        }
    return params


def _validate_cc_condition(filename, path, condition, issues):
    if not isinstance(condition, dict):
        issues.append(ConfigIssue(filename, path, "ERROR", "condition must be an object"))
        return None
    _check_unknown_fields(filename, path, condition, CC_CONDITION_FIELDS, issues)
    attribute = condition.get("attribute")
    if not isinstance(attribute, str) or not attribute.strip():
        issues.append(ConfigIssue(filename, f"{path}.attribute", "ERROR",
                                  "missing condition attribute"))
    if "value" not in condition:
        issues.append(ConfigIssue(filename, f"{path}.value", "ERROR", "missing condition value"))
    else:
        value = condition["value"]
        if not (isinstance(value, bool) or _finite_number(value)):
            issues.append(ConfigIssue(filename, f"{path}.value", "ERROR",
                                      "condition value must be a boolean or finite number"))
    if isinstance(attribute, str) and attribute.strip() and "value" in condition:
        value = condition["value"]
        if isinstance(value, bool) or _finite_number(value):
            return attribute, value
    return None


def _validate_cc_range_field(filename, path, value, issues):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "range must be a two-element array"))
        return
    lo, hi = value
    if lo is not None and not _finite_number(lo):
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "range minimum must be null or a finite number"))
    if hi is not None and not _finite_number(hi):
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "range maximum must be null or a finite number"))
    if _finite_number(lo) and _finite_number(hi) and float(lo) > float(hi):
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "range minimum must not exceed maximum"))


def _validate_cc_accepts(filename, path, accepts, param_info, issues):
    if not isinstance(accepts, dict):
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "accepts must be an object"))
        return
    _check_unknown_fields(filename, path, accepts, CC_ACCEPTS_FIELDS, issues)
    if not any(key in accepts for key in CC_ACCEPTS_FIELDS):
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "accepts must declare range, values or requires"))
    if "range" in accepts:
        _validate_cc_range_field(filename, f"{path}.range", accepts["range"], issues)
    if "values" in accepts:
        values = accepts["values"]
        if not isinstance(values, list) or not values:
            issues.append(ConfigIssue(filename, f"{path}.values", "ERROR",
                                      "values must be a non-empty array"))
        elif not all(_finite_number(value) for value in values):
            issues.append(ConfigIssue(filename, f"{path}.values", "ERROR",
                                      "values must contain finite numbers"))
    if "requires" in accepts:
        requires = accepts["requires"]
        if not isinstance(requires, dict):
            issues.append(ConfigIssue(filename, f"{path}.requires", "ERROR",
                                      "requires must be an object"))
        else:
            for name, required_values in requires.items():
                req_path = f"{path}.requires.{name}"
                if name not in param_info:
                    issues.append(ConfigIssue(filename, req_path, "ERROR",
                                              f"parameter '{name}' is not declared in common.json"))
                if (not isinstance(required_values, list) or not required_values
                        or not all(_finite_number(value) for value in required_values)):
                    issues.append(ConfigIssue(filename, req_path, "ERROR",
                                              "required values must be a non-empty array of finite numbers"))


def _validate_cc_derived(filename, path, derived, param_info, issues):
    if not isinstance(derived, list) or not derived:
        issues.append(ConfigIssue(filename, path, "ERROR",
                                  "derived must be a non-empty array"))
        return
    seen = set()
    for index, item in enumerate(derived):
        item_path = f"{path}[{index}]"
        if not isinstance(item, dict):
            issues.append(ConfigIssue(filename, item_path, "ERROR",
                                      "derived output must be an object"))
            continue
        _check_unknown_fields(filename, item_path, item, CC_DERIVED_FIELDS, issues)
        attribute = item.get("attribute")
        if not isinstance(attribute, str) or not attribute.strip():
            issues.append(ConfigIssue(filename, f"{item_path}.attribute", "ERROR",
                                      "missing derived attribute name"))
        elif attribute in seen:
            issues.append(ConfigIssue(filename, f"{item_path}.attribute", "ERROR",
                                      f"duplicate derived attribute '{attribute}'"))
        else:
            seen.add(attribute)
        encoding = item.get("encoding")
        if not isinstance(encoding, str) or encoding not in CC_DERIVED_ENCODINGS:
            issues.append(ConfigIssue(filename, f"{item_path}.encoding", "ERROR",
                                      f"unknown derived encoding {encoding!r}"))
        elif encoding in ("constant", "shift_rgb"):
            if "value" not in item:
                issues.append(ConfigIssue(filename, f"{item_path}.value", "ERROR",
                                          f"{encoding} encoding requires value"))
            elif not _finite_number(item["value"]):
                issues.append(ConfigIssue(filename, f"{item_path}.value", "ERROR",
                                          f"{encoding} value must be a finite number"))
            if "parameter" in item:
                issues.append(ConfigIssue(filename, f"{item_path}.parameter", "ERROR",
                                          f"{encoding} encoding must not declare parameter"))
        elif encoding in ("power", "parameter_copy"):
            parameter = item.get("parameter")
            if not isinstance(parameter, str) or parameter not in param_info:
                issues.append(ConfigIssue(filename, f"{item_path}.parameter", "ERROR",
                                          f"{encoding} encoding requires a declared parameter, got {parameter!r}"))
            if "value" in item:
                issues.append(ConfigIssue(filename, f"{item_path}.value", "ERROR",
                                          f"{encoding} encoding must not declare value"))
        if "range" in item:
            _validate_cc_range_field(filename, f"{item_path}.range", item["range"], issues)


def _validate_cc_mapping(filename, path, mapping, index, param_info, issues):
    if not isinstance(mapping, dict):
        issues.append(ConfigIssue(filename, path, "ERROR", "parameter mapping must be an object"))
        return None
    _check_unknown_fields(filename, path, mapping, CC_MAPPING_FIELDS, issues)

    parameter = mapping.get("parameter")
    attribute = mapping.get("attribute")
    encoding = mapping.get("encoding")

    if "writable" in mapping and not isinstance(mapping["writable"], bool):
        issues.append(ConfigIssue(filename, f"{path}.writable", "ERROR",
                                  "writable must be a boolean"))
    if "target_only" in mapping and not isinstance(mapping["target_only"], bool):
        issues.append(ConfigIssue(filename, f"{path}.target_only", "ERROR",
                                  "target_only must be a boolean"))
    if "accepts" in mapping:
        _validate_cc_accepts(filename, f"{path}.accepts", mapping["accepts"],
                             param_info, issues)
    if "derived" in mapping:
        _validate_cc_derived(filename, f"{path}.derived", mapping["derived"],
                             param_info, issues)
        if isinstance(mapping["derived"], list):
            for n, rule in enumerate(mapping["derived"]):
                if not isinstance(rule, dict):
                    continue
                linked = rule.get("encoding")
                if ((linked == "shift_rgb" and (encoding != "uniform_rgb" or parameter != "offset"))
                        or (linked == "parameter_copy" and (
                            encoding != "power_contrast_float"
                            or rule.get("parameter") != "contrast_pivot"))):
                    issues.append(ConfigIssue(filename, f"{path}.derived[{n}]", "ERROR",
                                              "incompatible linked parameter encoding"))

    if not isinstance(parameter, str) or not parameter.strip():
        issues.append(ConfigIssue(filename, f"{path}.parameter", "ERROR",
                                  "missing parameter name"))
        parameter = None
    elif parameter not in param_info:
        issues.append(ConfigIssue(filename, f"{path}.parameter", "ERROR",
                                  f"parameter '{parameter}' is not declared in common.json"))
        parameter = None

    if not isinstance(attribute, str) or not attribute.strip():
        issues.append(ConfigIssue(filename, f"{path}.attribute", "ERROR",
                                  "missing attribute name"))
    encoding_info = (CC_ENCODING_TYPES.get(encoding)
                     if isinstance(encoding, str) else None)
    if encoding_info is None:
        issues.append(ConfigIssue(filename, f"{path}.encoding", "ERROR",
                                  f"unknown encoding {encoding!r}"))
    spec = param_info.get(parameter) if parameter else None
    if encoding_info is not None:
        if spec and spec.get("type") != encoding_info.common:
            requirement = ("an rgb parameter" if encoding_info.common == "rgb"
                           else "a float parameter")
            issues.append(ConfigIssue(filename, f"{path}.encoding", "ERROR",
                                      f"{encoding} requires {requirement}"))
        if encoding in ("hue_degrees", "hsv_hue_turns") and parameter not in (None, "hue"):
            issues.append(ConfigIssue(filename, f"{path}.encoding", "ERROR",
                                      f"{encoding} is only valid for hue"))
        if encoding == "hsv_saturation" and parameter != "saturation":
            issues.append(ConfigIssue(filename, f"{path}.encoding", "ERROR",
                                      "hsv_saturation is only valid for saturation"))
        if encoding in ("power_contrast_rgb", "power_contrast_float") and (
                parameter != "contrast" or mapping.get("algorithm") != "power"):
            issues.append(ConfigIssue(filename, f"{path}.encoding", "ERROR",
                                      "power contrast requires contrast with algorithm power"))
        if parameter == "hue" and encoding not in ("hue_degrees", "hsv_hue_turns"):
            issues.append(ConfigIssue(filename, f"{path}.encoding", "ERROR",
                                      "hue requires hue_degrees or hsv_hue_turns encoding"))

    algorithm = mapping.get("algorithm")
    if parameter in CC_ALGORITHMS:
        allowed = CC_ALGORITHMS[parameter]
        if algorithm not in allowed:
            issues.append(ConfigIssue(filename, f"{path}.algorithm", "ERROR",
                                      f"invalid algorithm {algorithm!r} for '{parameter}'"))
    elif "algorithm" in mapping:
        issues.append(ConfigIssue(filename, f"{path}.algorithm", "ERROR",
                                  "algorithm is only valid for contrast, saturation and hue"))

    if "fixed_pivot" in mapping:
        if parameter != "contrast":
            issues.append(ConfigIssue(filename, f"{path}.fixed_pivot", "ERROR",
                                      "fixed_pivot is only valid for contrast"))
        elif algorithm != "linear":
            issues.append(ConfigIssue(filename, f"{path}.fixed_pivot", "ERROR",
                                      "fixed_pivot is only valid for linear contrast"))
        if not _finite_number(mapping["fixed_pivot"]):
            issues.append(ConfigIssue(filename, f"{path}.fixed_pivot", "ERROR",
                                      "fixed_pivot must be a finite number"))

    if encoding == "hue_degrees":
        if "period" not in mapping:
            issues.append(ConfigIssue(filename, f"{path}.period", "ERROR",
                                      "hue_degrees requires period"))
        elif not _finite_number(mapping["period"]) or float(mapping["period"]) <= 0:
            issues.append(ConfigIssue(filename, f"{path}.period", "ERROR",
                                      "period must be a finite number > 0"))
        if "center" not in mapping:
            issues.append(ConfigIssue(filename, f"{path}.center", "ERROR",
                                      "hue_degrees requires center"))
        elif not _finite_number(mapping["center"]):
            issues.append(ConfigIssue(filename, f"{path}.center", "ERROR",
                                      "center must be a finite number"))
    else:
        for field in ("period", "center"):
            if field in mapping:
                issues.append(ConfigIssue(filename, f"{path}.{field}", "ERROR",
                                          f"{field} is only valid with hue_degrees"))

    if "range" in mapping:
        _validate_cc_range_field(filename, f"{path}.range", mapping["range"], issues)

    return {
        "index": index,
        "parameter": parameter,
        "attribute": attribute,
        "algorithm": algorithm,
        "has_fixed_pivot": "fixed_pivot" in mapping,
    }


def _validate_cc_mode(filename, path, mode, param_info, issues):
    if not isinstance(mode, dict):
        issues.append(ConfigIssue(filename, path, "ERROR", "mode must be an object"))
        return None
    _check_unknown_fields(filename, path, mode, CC_MODE_FIELDS, issues)

    mode_id = mode.get("id")
    if not isinstance(mode_id, str) or not mode_id.strip():
        issues.append(ConfigIssue(filename, f"{path}.id", "ERROR",
                                  "mode id must be a non-empty string"))
    unsupported = None
    if "unsupported_reason" in mode:
        unsupported = mode["unsupported_reason"]
        if not isinstance(unsupported, str) or not unsupported.strip():
            issues.append(ConfigIssue(filename, f"{path}.unsupported_reason", "ERROR",
                                      "unsupported_reason must be a non-empty string"))

    conditions = []
    when = mode.get("when")
    seen_conditions = {}
    if not isinstance(when, list):
        issues.append(ConfigIssue(filename, f"{path}.when", "ERROR",
                                  "when must be an array"))
    else:
        for j, condition in enumerate(when):
            result = _validate_cc_condition(filename, f"{path}.when[{j}]", condition, issues)
            if result is None:
                continue
            attr, value = result
            canonical = _canonical_switch_value(value)
            if attr in seen_conditions:
                if seen_conditions[attr] == canonical:
                    issues.append(ConfigIssue(filename, f"{path}.when[{j}].attribute", "ERROR",
                                              f"duplicate condition for attribute '{attr}'"))
                else:
                    issues.append(ConfigIssue(filename, f"{path}.when[{j}].attribute", "ERROR",
                                              f"conflicting conditions for attribute '{attr}'"))
            else:
                seen_conditions[attr] = canonical
                conditions.append((attr, canonical))

    mappings = []
    params = mode.get("params")
    if not isinstance(params, list):
        issues.append(ConfigIssue(filename, f"{path}.params", "ERROR",
                                  "params must be an array"))
    else:
        for j, mapping in enumerate(params):
            result = _validate_cc_mapping(filename, f"{path}.params[{j}]", mapping,
                                          j, param_info, issues)
            if result is not None:
                mappings.append(result)

    by_parameter = {}
    for item in mappings:
        param = item["parameter"]
        if param:
            by_parameter.setdefault(param, []).append(item)
    for param, items in by_parameter.items():
        spec = param_info.get(param)
        combine = spec.get("combine") if spec else "single"
        if len(items) > 1 and combine not in ("multiply", "add"):
            for item in items[1:]:
                issues.append(ConfigIssue(
                    filename, f"{path}.params[{item['index']}].parameter", "ERROR",
                    f"duplicate mapping for parameter '{param}' (combine is '{combine}')"))

    for item in mappings:
        if item["parameter"] != "contrast" or item["algorithm"] != "linear":
            continue
        has_pivot_mapping = "contrast_pivot" in by_parameter
        fixed = item["has_fixed_pivot"]
        if fixed and has_pivot_mapping:
            issues.append(ConfigIssue(
                filename, f"{path}.params[{item['index']}].fixed_pivot", "ERROR",
                "linear contrast requires exactly one of fixed_pivot or a "
                "contrast_pivot mapping (both declared)"))
        elif not fixed and not has_pivot_mapping:
            issues.append(ConfigIssue(
                filename, f"{path}.params[{item['index']}].algorithm", "ERROR",
                "linear contrast requires either fixed_pivot or a contrast_pivot "
                "mapping in the same mode"))

    return {
        "id": mode_id,
        "path": path,
        "unsupported": "unsupported_reason" in mode,
        "conditions": conditions,
    }


def _validate_cc_node(filename, raw, param_info, issues,
                      renderer_definitions=None):
    if not isinstance(raw, dict):
        issues.append(ConfigIssue(filename, "", "ERROR", "top level must be an object"))
        return None
    _check_unknown_fields(filename, "", raw, CC_NODE_FIELDS, issues)

    node_type = raw.get("node_type")
    if not isinstance(node_type, str) or not node_type.strip():
        issues.append(ConfigIssue(filename, "node_type", "ERROR",
                                  "missing node_type string"))
        node_type = None
    elif filename != f"{node_type}.json":
        issues.append(ConfigIssue(
            filename, "node_type", "ERROR",
            f"node_type '{node_type}' does not match filename '{filename}'"))

    for field in ("renderer", "plugin", "input", "output"):
        _require_string(filename, "", raw, field, issues)
    roles = raw.get("output_roles", {})
    if "input_mask" in raw:
        _require_string(filename, "", raw, "input_mask", issues)
    if not isinstance(roles, dict):
        issues.append(ConfigIssue(filename, "output_roles", "ERROR", "expected an object"))
    else:
        _check_unknown_fields(filename, "output_roles", roles, {"red", "green", "blue", "alpha"}, issues)
        seen = []
        for role, attr in roles.items():
            if (not isinstance(attr, str) or not attr.isidentifier()
                    or attr in seen or attr == raw.get("output")):
                issues.append(ConfigIssue(filename, f"output_roles.{role}", "ERROR",
                                          "expected a distinct attribute name"))
            seen.append(attr)
    renderer = raw.get("renderer")
    if (renderer_definitions is not None and isinstance(renderer, str)
            and renderer.strip() and renderer not in renderer_definitions):
        issues.append(ConfigIssue(
            filename, "renderer", "ERROR",
            f"unknown renderer '{renderer}' "
            f"(not declared in {RENDERER_REGISTRY_FILENAME})"))

    default_target = raw.get("default_target")
    if "default_target" not in raw:
        issues.append(ConfigIssue(filename, "default_target", "ERROR",
                                  "missing boolean default_target"))
    elif not isinstance(default_target, bool):
        issues.append(ConfigIssue(filename, "default_target", "ERROR",
                                  "default_target must be a boolean"))
        default_target = None

    modes = []
    mode_paths = {}
    mode_by_id = {}
    raw_modes = raw.get("modes")
    if not isinstance(raw_modes, list):
        issues.append(ConfigIssue(filename, "modes", "ERROR", "modes must be an array"))
    else:
        for i, mode in enumerate(raw_modes):
            path = f"modes[{i}]"
            parsed = _validate_cc_mode(filename, path, mode, param_info, issues)
            if parsed is None:
                continue
            modes.append(parsed)
            mode_id = parsed["id"]
            if isinstance(mode_id, str) and mode_id.strip():
                if mode_id in mode_by_id:
                    issues.append(ConfigIssue(filename, f"{path}.id", "ERROR",
                                              f"duplicate mode id '{mode_id}'"))
                else:
                    mode_by_id[mode_id] = parsed
                    mode_paths[mode_id] = path

    for i, first in enumerate(modes):
        for second in modes[i + 1:]:
            first_map = dict(first["conditions"])
            second_map = dict(second["conditions"])
            shared = set(first_map) & set(second_map)
            if all(first_map[attr] == second_map[attr] for attr in shared):
                issues.append(ConfigIssue(
                    filename, second["path"] + ".when", "ERROR",
                    f"modes '{first['id']}' and '{second['id']}' are ambiguous: "
                    "both can match the same switch values"))

    target_modes = raw.get("target_modes")
    if not isinstance(target_modes, list):
        issues.append(ConfigIssue(filename, "target_modes", "ERROR",
                                  "target_modes must be an array"))
        target_modes = None
    else:
        seen_targets = set()
        for k, mode_id in enumerate(target_modes):
            path = f"target_modes[{k}]"
            if not isinstance(mode_id, str) or not mode_id.strip():
                issues.append(ConfigIssue(filename, path, "ERROR",
                                          "target mode id must be a non-empty string"))
                continue
            if mode_id in seen_targets:
                issues.append(ConfigIssue(filename, path, "ERROR",
                                          f"duplicate target mode '{mode_id}'"))
                continue
            seen_targets.add(mode_id)
            if mode_id not in mode_by_id:
                issues.append(ConfigIssue(filename, path, "ERROR",
                                          f"target mode '{mode_id}' is not declared"))
            elif mode_by_id[mode_id]["unsupported"]:
                issues.append(ConfigIssue(filename, path, "ERROR",
                                          f"target mode '{mode_id}' is unsupported"))

    if default_target is True and isinstance(target_modes, list) and not target_modes:
        issues.append(ConfigIssue(filename, "target_modes", "ERROR",
                                  "default_target node must declare at least one target mode"))

    return {
        "filename": filename,
        "node_type": node_type,
        "renderer": raw.get("renderer") if isinstance(raw.get("renderer"), str) else None,
        "default_target": default_target,
        "target_modes": target_modes,
    }


def validate_color_correction_files(config_dir=None, issues=None,
                                    renderer_definitions=None):
    config_dir = config_dir or default_config_dir()
    issues = issues if issues is not None else []
    cc_dir = os.path.join(config_dir, "colorCorrection")
    if not os.path.isdir(cc_dir):
        issues.append(ConfigIssue("colorCorrection", "", "ERROR",
                                  f"color correction config directory is missing: {cc_dir}"))
        return issues

    common_path = os.path.join(cc_dir, "common.json")
    common_raw = _load_json(common_path, issues)
    param_info = _validate_cc_common(common_raw, issues) if common_raw is not None else {}

    seen_node_types = {}
    nodes = []
    try:
        filenames = sorted(os.listdir(cc_dir))
    except Exception as exc:  # noqa: silent-fallback reported as a ConfigIssue
        issues.append(ConfigIssue("colorCorrection", "", "ERROR",
                                  f"failed to list color correction config directory: {exc}"))
        return issues
    for filename in filenames:
        if not filename.endswith(".json") or filename == "common.json":
            continue
        raw = _load_json(os.path.join(cc_dir, filename), issues)
        if raw is None:
            continue
        node = _validate_cc_node(filename, raw, param_info, issues,
                                 renderer_definitions)
        if node is None:
            continue
        nodes.append(node)
        node_type = node.get("node_type")
        if isinstance(node_type, str) and node_type:
            if node_type in seen_node_types:
                issues.append(ConfigIssue(
                    filename, "node_type", "ERROR",
                    f"duplicate node_type '{node_type}' "
                    f"(already defined in {seen_node_types[node_type]})"))
            else:
                seen_node_types[node_type] = filename

    by_renderer = {}
    for node in nodes:
        renderer = node.get("renderer")
        if isinstance(renderer, str) and renderer:
            by_renderer.setdefault(renderer, []).append(node)
    for renderer in sorted(by_renderer):
        group = by_renderer[renderer]
        defaults = [node for node in group if node.get("default_target") is True]
        if not defaults:
            issues.append(ConfigIssue(
                group[0]["filename"], "default_target", "ERROR",
                f"renderer '{renderer}' has no default_target node"))
        elif len(defaults) > 1:
            names = ", ".join(node["filename"] for node in defaults)
            for node in defaults:
                issues.append(ConfigIssue(
                    node["filename"], "default_target", "ERROR",
                    f"renderer '{renderer}' has multiple default_target nodes: {names}"))
    return issues


# --------------------------------------------------------------------------- #
# Cross references
# --------------------------------------------------------------------------- #

def validate_cross_references(config_dir=None, issues=None, registry=None):
    """Check that configs only reference attributes/roles that actually exist."""
    config_dir = config_dir or default_config_dir()
    issues = issues if issues is not None else []
    if registry is None:
        registry = _schema_renderer_registry(config_dir, issues)
    renderer_definitions, registry_ok = registry

    common_raw = _load_json(os.path.join(config_dir, "material", "common.json"), issues)
    common_attrs = set()
    if isinstance(common_raw, dict):
        for group, data in common_raw.items():
            if isinstance(data, dict):
                common_attrs.update(data.keys())

    mat_dir = os.path.join(config_dir, "material")
    if os.path.isdir(mat_dir):
        for filename in sorted(os.listdir(mat_dir)):
            if not filename.endswith(".json") or filename == "common.json":
                continue
            raw = _load_json(os.path.join(mat_dir, filename), issues)
            if not isinstance(raw, dict):
                continue
            for section_name, section_data in raw.items():
                if section_name == "material" or not isinstance(section_data, dict):
                    continue
                if section_name == "displacement":
                    continue
                for key, value in section_data.items():
                    if key == "prerequisites" or not isinstance(value, str) or not value:
                        continue
                    if key not in common_attrs:
                        issues.append(ConfigIssue(
                            filename, f"{section_name}.{key}", "WARN",
                            f"'{key}' is not declared in common.json"))

    texture_channels = _load_json(
        os.path.join(config_dir, "texture_channels.json"), issues)
    channels = texture_channels.get("channels") if isinstance(texture_channels, dict) else None
    if isinstance(channels, dict):
        for channel_name, data in channels.items():
            if not isinstance(data, dict):
                issues.append(ConfigIssue(
                    "texture_channels.json", f"channels.{channel_name}", "ERROR",
                    "channel must be an object"))
                continue
            common_attr = data.get("common_attr")
            if not isinstance(common_attr, str) or not common_attr:
                issues.append(ConfigIssue(
                    "texture_channels.json", f"channels.{channel_name}.common_attr",
                    "ERROR", "missing common_attr"))
            elif common_attrs and common_attr not in common_attrs:
                issues.append(ConfigIssue(
                    "texture_channels.json", f"channels.{channel_name}.common_attr",
                    "ERROR", f"unknown common attribute '{common_attr}'"))

    naming = _load_json(os.path.join(config_dir, "builder_naming.json"), issues)
    if isinstance(naming, dict):
        colors = naming.get("layered_colors")
        modes = naming.get("layered_blend_modes")
        if isinstance(colors, list) and isinstance(modes, list) and len(colors) != len(modes):
            issues.append(ConfigIssue(
                "builder_naming.json", "layered_colors", "ERROR",
                f"layered_colors ({len(colors)}) and layered_blend_modes "
                f"({len(modes)}) must have the same length"))

    # Every non-native renderer section must be backed by at least one material.
    material_renderers = set()
    if os.path.isdir(mat_dir):
        for filename in sorted(os.listdir(mat_dir)):
            if not filename.endswith(".json") or filename == "common.json":
                continue
            raw = _load_json(os.path.join(mat_dir, filename), issues)
            material = raw.get("material") if isinstance(raw, dict) else None
            if isinstance(material, dict) and isinstance(material.get("renderer"), str):
                material_renderers.add(material["renderer"])

    bump_raw = _load_json(os.path.join(config_dir, "bumpNormal.json"), issues)
    if isinstance(bump_raw, dict) and registry_ok:
        for renderer in bump_raw:
            if renderer == "common":
                continue
            definition = renderer_definitions.get(renderer)
            if definition is None or definition.native:
                continue
            if renderer not in material_renderers:
                issues.append(ConfigIssue(
                    "bumpNormal.json", renderer, "ERROR",
                    f"renderer '{renderer}' has no material config"))

    cc_dir = os.path.join(config_dir, "colorCorrection")
    if os.path.isdir(cc_dir) and registry_ok:
        for filename in sorted(os.listdir(cc_dir)):
            if not filename.endswith(".json") or filename == "common.json":
                continue
            raw = _load_json(os.path.join(cc_dir, filename), issues)
            if not isinstance(raw, dict):
                continue
            renderer = raw.get("renderer")
            if not isinstance(renderer, str) or not renderer:
                continue
            definition = renderer_definitions.get(renderer)
            if definition is None or definition.native:
                continue
            if renderer not in material_renderers:
                issues.append(ConfigIssue(
                    filename, "renderer", "ERROR",
                    f"renderer '{renderer}' has no material config"))

    return issues


def run_all(config_dir=None):
    """All offline checks as a list of :class:`ConfigIssue` (errors first)."""
    config_dir = config_dir or default_config_dir()
    issues = []
    registry = _schema_renderer_registry(config_dir, issues)
    validate_material_files(config_dir, issues, registry=registry)
    validate_renderer_files(config_dir, issues, registry=registry)
    validate_cross_references(config_dir, issues, registry=registry)
    issues.sort(key=lambda issue: (issue.level != "ERROR", issue.filename, issue.field_path))
    return issues
