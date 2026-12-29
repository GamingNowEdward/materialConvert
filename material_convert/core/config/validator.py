import json
import math
import os
from dataclasses import dataclass

import maya.cmds as _cmds

from . import schema as config_schema
from .loader import ConfigLoader
from ..logger import get_logger, LogLevel as Level


@dataclass
class CheckResult:
    level: str
    scope: str
    detail: str


class ConfigValidator:

    VALIDATION_PREFIX = "configValidation_"
    DISPLACEMENT_KEYS = {"node_type", "displacementScale", "displacementTexture",
                         "file_source", "lyr_src", "output"}

    def __init__(self, loader=None, cmds_module=None, logger=None):
        self.loader = loader or ConfigLoader()
        self.cmds = cmds_module or _cmds
        self._results = []
        self._created = []
        self._counter = 0
        self._plugin_cache = {}
        self.log = logger or get_logger()
        self._bn_raw = None

    def _reset(self):
        self._results = []
        self._created = []
        self._counter = 0
        self._plugin_cache = {}

    def _add(self, level, scope, detail, nodes=()):
        self._results.append(CheckResult(level=level, scope=scope, detail=detail))
        self.log.log(
            level, detail, source="ConfigValidator", scope=scope, nodes=nodes,
            event="validation_check",
            details={"level": level, "scope": scope, "detail": detail},
        )

    def _make_name(self):
        self._counter += 1
        return f"{self.VALIDATION_PREFIX}{self._counter}"

    def _read_raw(self, filename):
        path = os.path.join(self.loader._CONFIG_DIR, filename)
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _plugin_for_renderer(self, renderer):
        for cfg in self.loader.get_all_material_configs().values():
            if cfg.renderer == renderer and cfg.plugin:
                return cfg.plugin
        return ""

    def _check_plugin(self, plugin, scope):
        if not plugin:
            return "ok"
        if plugin in self._plugin_cache:
            return self._plugin_cache[plugin]

        cmds = self.cmds
        try:
            loaded = bool(cmds.pluginInfo(plugin, query=True, loaded=True))
        except Exception as exc:
            loaded = False
            self.log.warn(f"pluginInfo query failed for '{plugin}': {exc}", source="ConfigValidator")

        if not loaded:
            try:
                cmds.loadPlugin(plugin)
                if not cmds.pluginInfo(plugin, query=True, loaded=True):
                    raise RuntimeError("plugin remains unloaded after loadPlugin")
            except Exception as exc:  # noqa: silent-fallback reported via _add(SKIP)
                self._plugin_cache[plugin] = "skip"
                self._add(Level.SKIP, scope,
                          f"plugin '{plugin}' failed to load ({exc}), skipped")
                return "skip"

        self._plugin_cache[plugin] = "ok"
        self._add(Level.INFO, scope, f"plugin '{plugin}' loaded")
        return "ok"

    def _create_temp(self, node_type, as_type, scope):
        name = self._make_name()
        try:
            if as_type == "shader":
                node = self.cmds.shadingNode(node_type, asShader=True, name=name)
            elif as_type == "texture":
                node = self.cmds.shadingNode(node_type, asTexture=True, name=name)
            else:
                node = self.cmds.shadingNode(node_type, asUtility=True, name=name)
        except Exception as e:  # noqa: silent-fallback reported via _add(ERROR)
            self._add(Level.ERROR, scope,
                      f"node_type '{node_type}' could not be created: {e}")
            return None
        self._created.append(node)
        self._add(Level.INFO, scope, f"node_type '{node_type}' created OK", nodes=(node,))
        return node

    def _check_attr(self, node, node_type, attr, scope, desc):
        try:
            exists = bool(self.cmds.attributeQuery(attr, node=node, exists=True))
        except Exception as exc:
            exists = False
            self.log.warn(f"attributeQuery failed for {attr} on {node_type}: {exc}", source="ConfigValidator", nodes=(node,))
        if exists:
            self._add(Level.OK, scope, f"{desc} -> OK on '{node_type}'", nodes=(node,))
        else:
            self._add(Level.ERROR, scope,
                      f"{desc} -> NOT FOUND on '{node_type}'", nodes=(node,))

    def _cleanup(self):
        for node in self._created:
            try:
                if self.cmds.objExists(node):
                    self.cmds.delete(node)
            except Exception as exc:
                self.log.warn(f"Failed to delete temporary validation node {node}: {exc}", source="ConfigValidator", nodes=(node,))
        self._created.clear()

    def validate_all(self):
        self._reset()
        self._validate_structure()
        try:
            self.validate_materials()
            self.validate_bump_normal()
            self.validate_color_correction()
        finally:
            self._cleanup()

        counts = {"OK": 0, "ERROR": 0, "WARN": 0, "SKIP": 0, "INFO": 0}
        for r in self._results:
            counts[r.level] += 1
        summary = {
            "total": len(self._results),
            "ok": counts[Level.OK],
            "error": counts[Level.ERROR],
            "warn": counts[Level.WARN],
            "skip": counts[Level.SKIP],
            "info": counts[Level.INFO],
        }
        self.log.info(
            f"Validation finished: {summary['ok']} OK, {summary['error']} ERROR, "
            f"{summary['warn']} WARN, {summary['skip']} SKIP, {summary['info']} INFO "
            f"({summary['total']} checks)",
            source="ConfigValidator",
            event="validation_summary",
            details=dict(summary),
        )
        return list(self._results), summary

    def _validate_structure(self):
        """Offline JSON structure/semantic checks, before any Maya node exists.

        Reports wrong field types, missing required fields, duplicate node types,
        dangling cross references and invalid ``normal_space`` values with their
        filename and field path.
        """
        for issue in config_schema.run_all(self.loader._CONFIG_DIR):
            level = Level.ERROR if issue.level == "ERROR" else Level.WARN
            detail = issue.message
            if issue.field_path:
                detail = f"{issue.field_path}: {detail}"
            self._add(level, f"config/{issue.filename}", detail)

    def validate_materials(self):
        for node_type in sorted(self.loader.get_all_material_configs()):
            config = self.loader.get_material_config(node_type)
            scope = f"material/{node_type}"
            renderer = config.renderer

            if config.plugin:
                if self._check_plugin(config.plugin, scope) == "skip":
                    continue

            node = self._create_temp(config.node_type, "shader", scope)
            if not node:
                continue

            for common_attr in sorted(config.attr_map):
                if common_attr in self.DISPLACEMENT_KEYS:
                    continue
                maya_attr = config.attr_map[common_attr]
                if not maya_attr:
                    self._add(Level.SKIP, scope,
                              f"attr '{common_attr}': empty mapping, skipped")
                    continue
                self._check_attr(node, config.node_type, maya_attr, scope,
                                 f"attr '{common_attr}' -> '{maya_attr}'")

            model = getattr(config, "metallic_model", None)
            if isinstance(model, dict) and model:
                for key in ("mode_attr", "model_attr", "energy_attr", "face", "edge", "exponent"):
                    self._check_attr(node, config.node_type, model[key], scope,
                                     f"metallic_model.{key} -> '{model[key]}'")
            for prereq_key in sorted(config.prerequisites):
                attr = config.prerequisites[prereq_key].get("attribute", "")
                if attr:
                    self._check_attr(node, config.node_type, attr, scope,
                                     f"prerequisite '{prereq_key}' -> '{attr}'")

            for common_attr in sorted(config.attr_prerequisites):
                attr = config.attr_prerequisites[common_attr].get("attribute", "")
                if attr:
                    self._check_attr(node, config.node_type, attr, scope,
                                     f"attr prerequisite '{common_attr}' -> '{attr}'")

            for common_attr in sorted(config.get_inverts()):
                spec = config.get_inverts()[common_attr]
                if isinstance(spec, dict):
                    attr = spec.get("attribute", "")
                    if attr:
                        self._check_attr(node, config.node_type, attr, scope,
                                         f"invert '{common_attr}' toggle -> '{attr}'")

            self._validate_emission_scale(config, scope)
            self._validate_displacement(config, scope)

    def _validate_emission_scale(self, config, scope):
        spec = getattr(config, "emission_scale", None)
        if spec is None or spec.kind == "constant":
            return
        sub = f"{scope}/emission_scale"
        node_type = spec.node_type
        attr = spec.attribute
        try:
            exists = bool(self.cmds.attributeQuery(attr, type=node_type, exists=True))
        except Exception as exc:  # noqa: silent-fallback reported via _add
            self._add(Level.ERROR, sub,
                      f"emission_scale: attributeQuery failed for '{attr}' on "
                      f"'{node_type}': {exc}")
            return
        if not exists:
            self._add(Level.ERROR, sub,
                      f"emission_scale: attribute '{attr}' NOT FOUND on "
                      f"node type '{node_type}'")
            return
        try:
            attr_type = self.cmds.attributeQuery(
                attr, type=node_type, attributeType=True)
        except Exception as exc:  # noqa: silent-fallback reported via _add
            self._add(Level.ERROR, sub,
                      f"emission_scale: failed to query attribute type for "
                      f"'{attr}' on '{node_type}': {exc}")
            return
        if not isinstance(attr_type, str) or not attr_type:
            self._add(Level.ERROR, sub,
                      f"emission_scale: attribute type for '{attr}' on "
                      f"'{node_type}' is unavailable")
            return
        if spec.kind == "number":
            allowed = ("float", "double", "long", "short", "byte")
            expected = "a numeric attribute"
        else:
            allowed = ("bool",)
            expected = "a boolean attribute"
        if attr_type not in allowed:
            self._add(Level.ERROR, sub,
                      f"emission_scale: attribute '{attr}' on '{node_type}' has "
                      f"type '{attr_type}', expected {expected}")
            return
        self._add(Level.OK, sub,
                  f"emission_scale: attribute '{attr}' on '{node_type}' -> "
                  f"OK ('{attr_type}')")

    def _validate_displacement(self, config, scope):
        disp_scope = f"{scope}/displacement"
        disp_type = config.displacement_node_type
        disp_in = config.displacement_texture

        if not disp_type and not disp_in:
            self._add(Level.SKIP, disp_scope, "no displacement config, skipped")
            return

        if disp_type:
            if disp_type == "displacementShader":
                self._add(Level.INFO, disp_scope,
                          f"node_type '{disp_type}' is a sentinel value, "
                          "node is still created for validation")
            disp_node = self._create_temp(disp_type, "shader", disp_scope)
            if not disp_node:
                return
        else:
            disp_node = None

        for attr in getattr(config, "displacement_vector_inputs", ()):
            self._check_attr(disp_node, disp_type, attr, disp_scope,
                             f"vector_inputs -> '{attr}'")
        if disp_in:
            self._check_attr(disp_node, disp_type, disp_in, disp_scope,
                             f"displacementTexture -> '{disp_in}'")

        if config.displacement_scale:
            self._check_attr(disp_node, disp_type, config.displacement_scale,
                             disp_scope,
                             f"displacementScale -> '{config.displacement_scale}'")

        if config.displacement_output:
            self._check_attr(disp_node, disp_type, config.displacement_output,
                             disp_scope,
                             f"output -> '{config.displacement_output}'")

        if config.displacement_file_source:
            f_node = self._create_temp("file", "texture", disp_scope)
            if f_node:
                self._check_attr(f_node, "file", config.displacement_file_source,
                                 disp_scope,
                                 f"file_source -> '{config.displacement_file_source}'")

        if config.displacement_lyr_src:
            lyr_node = self._create_temp("layeredTexture", "texture", disp_scope)
            if lyr_node:
                self._check_attr(lyr_node, "layeredTexture",
                                 config.displacement_lyr_src, disp_scope,
                                 f"lyr_src -> '{config.displacement_lyr_src}'")

    def validate_bump_normal(self):
        for renderer in sorted(self.loader.get_all_bn_configs()):
            bn = self.loader.get_bump_normal_config(renderer)
            scope = f"bumpNormal/{renderer}"
            plugin = self._plugin_for_renderer(renderer)
            if self._check_plugin(plugin, scope) == "skip":
                continue

            for mode in ("bump", "normal"):
                mapping = getattr(bn, mode)
                if not mapping:
                    continue
                self._validate_bn_mapping(mapping, renderer, mode, scope)

            for extra in getattr(bn, "normal_extras", []):
                self._validate_bn_extra(extra, renderer, scope)

    def _validate_bn_extra(self, mapping, renderer, scope):
        """Validate an extra normal node type declared under ``normal.extra_nodes``."""
        sub = f"{scope}.normal.extra.{mapping.node_type or '?'}"
        if not mapping.node_type:
            self._add(Level.ERROR, sub, "extra normal node_type is empty")
            return

        node = self._create_temp(mapping.node_type, "utility", sub)
        if not node:
            return

        for label, attr in (("path", mapping.path),
                            ("output", mapping.output),
                            ("scale", mapping.scale)):
            if not attr:
                continue
            self._check_attr(node, mapping.node_type, attr, sub,
                             f"{label} -> '{attr}'")

        if mapping.file_source:
            f_node = self._create_temp("file", "texture", sub)
            if f_node:
                self._check_attr(f_node, "file", mapping.file_source, sub,
                                 f"file_source -> '{mapping.file_source}'")

    def _validate_bn_mapping(self, mapping, renderer, mode, scope):
        sub = f"{scope}.{mode}"
        raw = self._bn_raw or self._read_raw("bumpNormal.json")
        self._bn_raw = raw
        renderer_data = raw.get(renderer, {}).get(mode, {}) if isinstance(raw.get(renderer, {}), dict) else {}

        def defined(field):
            return field in renderer_data

        if mapping.is_material_attribute:
            mat_node_type = self._material_type_for_renderer(renderer)
            if not mat_node_type:
                self._add(Level.SKIP, sub,
                          "is_material_attribute but no material config for "
                          "renderer, skipped")
                return
            node = self._create_temp(mat_node_type, "shader", sub)
            if not node:
                return
            for label, attr in (("scale", mapping.scale),
                                ("input", mapping.input),
                                ("is_normal", mapping.is_normal)):
                if not attr:
                    continue
                if not defined(label):
                    self._add(Level.SKIP, sub,
                              f"{label} uses common default, skipped")
                    continue
                self._check_attr(node, mat_node_type, attr, sub,
                                 f"{label} -> '{attr}'")
            return

        if not mapping.node_type:
            self._add(Level.ERROR, sub,
                      "node_type is empty for standalone bump/normal mode")
            return

        node = self._create_temp(mapping.node_type, "utility", sub)
        if not node:
            return

        for label, attr in (("scale", mapping.scale),
                            ("input", mapping.input),
                            ("output", mapping.output),
                            ("is_normal", mapping.is_normal)):
            if not attr:
                continue
            if not defined(label):
                self._add(Level.SKIP, sub,
                          f"{label} uses common default, skipped")
                continue
            self._check_attr(node, mapping.node_type, attr, sub,
                             f"{label} -> '{attr}'")

        if mapping.file_source:
            f_node = self._create_temp("file", "texture", sub)
            if f_node:
                self._check_attr(f_node, "file", mapping.file_source, sub,
                                 f"file_source -> '{mapping.file_source}'")

    def _material_type_for_renderer(self, renderer):
        for node_type, cfg in self.loader.get_all_material_configs().items():
            if cfg.renderer == renderer:
                return cfg.node_type
        return ""

    def _cc_attr_exists(self, node, node_type, attr, scope, path):
        try:
            exists = bool(self.cmds.attributeQuery(attr, node=node, exists=True))
        except Exception as exc:  # noqa: silent-fallback reported via _add
            self._add(Level.ERROR, scope,
                      f"{path}: attributeQuery failed for '{attr}' on '{node_type}': {exc}",
                      nodes=(node,))
            return False
        if not exists:
            self._add(Level.ERROR, scope,
                      f"{path}: attribute '{attr}' NOT FOUND on '{node_type}'",
                      nodes=(node,))
            return False
        self._add(Level.OK, scope, f"{path}: attribute '{attr}' found on '{node_type}'",
                  nodes=(node,))
        return True

    def _cc_attr_type(self, node, node_type, attr, scope, path):
        try:
            attr_type = self.cmds.attributeQuery(attr, node=node, attributeType=True)
        except Exception as exc:  # noqa: silent-fallback reported via _add
            self._add(Level.ERROR, scope,
                      f"{path}: failed to query attribute type for '{attr}' "
                      f"on '{node_type}': {exc}", nodes=(node,))
            return None
        if not isinstance(attr_type, str) or not attr_type:
            self._add(Level.ERROR, scope,
                      f"{path}: attribute type for '{attr}' on '{node_type}' is unavailable",
                      nodes=(node,))
            return None
        return attr_type

    def _cc_attr_bound(self, node, attr, bound):
        try:
            value = self.cmds.attributeQuery(attr, node=node, **{bound: True})
        except Exception as exc:  # noqa: silent-fallback query fails when no hard bound exists
            return None
        if isinstance(value, (list, tuple)):
            if not value:
                return None
            value = value[0]
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    def _cc_enum_count(self, node, attr):
        try:
            enum_values = self.cmds.attributeQuery(attr, node=node, listEnum=True)
        except Exception as exc:
            self.log.debug(f"listEnum failed for {attr}: {exc}",
                           source="ConfigValidator", nodes=(node,))
            return None
        if isinstance(enum_values, (list, tuple)):
            names = []
            for item in enum_values:
                if isinstance(item, str):
                    names.extend(part for part in item.split(":") if part != "")
            return len(names) if names else None
        if isinstance(enum_values, str):
            names = [part for part in enum_values.split(":") if part != ""]
            return len(names) if names else None
        return None

    def _validate_cc_condition(self, node, node_type, condition, scope, path):
        attr = condition.attribute
        attr_path = f"{path}.attribute"
        if not self._cc_attr_exists(node, node_type, attr, scope, attr_path):
            return
        attr_type = self._cc_attr_type(node, node_type, attr, scope, attr_path)
        if not attr_type:
            return
        value = condition.value
        if attr_type == "bool":
            valid = isinstance(value, bool)
            if not valid and isinstance(value, (int, float)) and not isinstance(value, bool):
                valid = float(value) in (0.0, 1.0)
            if not valid:
                self._add(Level.ERROR, scope,
                          f"{path}.value: value {value!r} is invalid for boolean "
                          f"attribute '{attr}'", nodes=(node,))
        elif attr_type == "enum":
            count = self._cc_enum_count(node, attr)
            valid = (isinstance(value, (int, float)) and not isinstance(value, bool)
                     and float(value).is_integer())
            if valid and count is not None:
                valid = 0 <= int(value) < count
            if not valid:
                self._add(Level.ERROR, scope,
                          f"{path}.value: value {value!r} is invalid for enum "
                          f"attribute '{attr}'", nodes=(node,))
        elif attr_type in ("long", "short", "byte", "int"):
            valid = (isinstance(value, (int, float)) and not isinstance(value, bool)
                     and float(value).is_integer())
            if not valid:
                self._add(Level.ERROR, scope,
                          f"{path}.value: value {value!r} is invalid for integer "
                          f"attribute '{attr}'", nodes=(node,))
        elif attr_type in ("float", "double"):
            if not (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and math.isfinite(float(value))):
                self._add(Level.ERROR, scope,
                          f"{path}.value: value {value!r} is invalid for numeric "
                          f"attribute '{attr}'", nodes=(node,))
        else:
            self._add(Level.ERROR, scope,
                      f"{path}.value: attribute '{attr}' has unsupported condition type "
                      f"'{attr_type}'", nodes=(node,))

    def _validate_cc_attribute(self, node, node_type, attr, declared_type,
                               attr_range, scope, path):
        attr_path = f"{path}.attribute"
        if not self._cc_attr_exists(node, node_type, attr, scope, attr_path):
            return
        attr_type = self._cc_attr_type(node, node_type, attr, scope, attr_path)
        if attr_type:
            expected = ("float3", "double3") if declared_type == "rgb" else ("float", "double")
            if attr_type not in expected:
                self._add(Level.ERROR, scope,
                          f"{path}.type: attribute '{attr}' on '{node_type}' has type "
                          f"'{attr_type}', expected '{declared_type}'", nodes=(node,))
        if attr_range is None:
            return
        declared_min, declared_max = attr_range
        hard_min = self._cc_attr_bound(node, attr, "min")
        hard_max = self._cc_attr_bound(node, attr, "max")
        tolerance = 1e-6
        if (declared_min is not None and hard_min is not None
                and declared_min < hard_min - tolerance):
            self._add(Level.ERROR, scope,
                      f"{path}.range: minimum {declared_min!r} is below hard minimum "
                      f"{hard_min!r} of '{attr}'", nodes=(node,))
        if (declared_max is not None and hard_max is not None
                and declared_max > hard_max + tolerance):
            self._add(Level.ERROR, scope,
                      f"{path}.range: maximum {declared_max!r} exceeds hard maximum "
                      f"{hard_max!r} of '{attr}'", nodes=(node,))

    def _validate_cc_mapping(self, node, node_type, mapping, scope, path):
        self._validate_cc_attribute(
            node, node_type, mapping.attribute, mapping.type,
            mapping.range, scope, path)
        for k, derived in enumerate(mapping.derived):
            self._validate_cc_attribute(
                node, node_type, derived.attribute, derived.type,
                derived.range, scope, f"{path}.derived[{k}]")

    def validate_color_correction(self):
        for node_type in sorted(self.loader.get_all_cc_configs()):
            config = self.loader.get_cc_config_by_node_type(node_type)
            scope = f"colorCorrection/{node_type}"
            if self._check_plugin(config.plugin, scope) == "skip":
                continue

            node = self._create_temp(config.node_type, "utility", scope)
            if not node:
                continue

            for field, attr in (("input", config.input), ("output", config.output)):
                if attr:
                    self._cc_attr_exists(node, config.node_type, attr, scope, field)
            if getattr(config, "input_mask", ""):
                self._cc_attr_exists(node, config.node_type, config.input_mask, scope, "input_mask")
            for role, attr in (getattr(config, "output_roles", None) or {}).items():
                self._cc_attr_exists(node, config.node_type, attr, scope, "output_roles." + role)

            for i, mode in enumerate(config.modes):
                mode_path = f"modes[{i}]"
                for j, condition in enumerate(mode.when):
                    self._validate_cc_condition(
                        node, config.node_type, condition, scope,
                        f"{mode_path}.when[{j}]")
                for j, mapping in enumerate(mode.params):
                    self._validate_cc_mapping(
                        node, config.node_type, mapping, scope,
                        f"{mode_path}.params[{j}]")
