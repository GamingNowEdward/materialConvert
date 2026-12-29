import copy
import json
import os
from dataclasses import dataclass
from types import MappingProxyType

from .cc_encoding import (cc_derived_encoding_native_type,
                          cc_encoding_native_type)
from .renderer_registry import (RENDERER_REGISTRY_FILENAME,
                                load_renderer_registry)
from .schema import (default_config_dir, validate_color_correction_files,
                     validate_conversion_rules)
from ..logger import get_logger


def normalize_keyword(kw):
    """Normalize keyword: lowercase and strip underscores/dashes, used for matching colorspace attribute names."""
    return kw.lower().replace("_", "").replace("-", "")


#: Keys inside a material section that describe the section rather than mapping a
#: common attribute to a Maya attribute.  They must not leak into ``attr_map``,
#: where they would only trigger pointless existence queries.
_NON_ATTR_SECTION_KEYS = frozenset(
    {"node_type", "file_source", "lyr_src", "output", "prerequisites"}
)

class NodeMapping:
    def __init__(self, data, renderer, defaults=None):
        merged = dict(defaults) if defaults else {}
        merged.update(data)
        data = merged
        self.renderer = renderer
        self.is_material_attribute = data.get("is_material_attribute", False)
        self.node_type = data.get("node_type", "")
        self.input = data.get("input", "")
        self.output = data.get("output", "")
        self.scale = data.get("scale", "")
        self.path = data.get("path", "")
        self.is_normal = data.get("is_normal", "")
        self.is_normal_value = data.get("is_normal_value", None)
        #: Optional ``{space: switch_value}`` map making the space of a normal
        #: explicit (Maya/Redshift/V-Ray encode tangent vs object space on the
        #: same switch attribute).  Renderers without a space switch omit it,
        #: which means "tangent only".
        self.normal_space = data.get("normal_space", {}) or {}
        self.file_source = data.get("file_source", "outColor")
        self.default_scale = data.get("default_scale", None)

    def matches_mode_value(self, actual):
        """Whether an is_normal switch value matches this mapping's mode value(s).

        ``is_normal_value`` may be a scalar (Redshift ``inputType``, V-Ray
        ``bumpMapType``) or a list (Maya ``bumpInterp``: 1=Tangent Space
        Normals, 2=Object Space Normals are both normal modes).
        """
        value = self.is_normal_value
        if isinstance(value, (list, tuple)):
            return actual in value
        return actual == value

    def effective_mode_value(self):
        """Concrete value to write when enabling this mode: the scalar itself,
        or the first element of a list (the preferred mode variant)."""
        value = self.is_normal_value
        if isinstance(value, (list, tuple)):
            return value[0] if value else None
        return value

    @property
    def supported_spaces(self):
        """Space names this mapping can switch to (empty = no space switch)."""
        return set(self.normal_space)

    def space_for_value(self, actual):
        """Reverse lookup: which space does an observed switch value mean."""
        for space, value in self.normal_space.items():
            if value == actual:
                return space
        return None

    def mode_value_for_space(self, space):
        """Switch value to write for *space*, or None when unsupported."""
        if not space or not self.normal_space:
            return None
        return self.normal_space.get(space)


class BumpNormalConfig:
    def __init__(self, data, renderer):
        self.renderer = renderer
        bump_data = data.get("bump", {})
        normal_data = data.get("normal", {})
        self.bump = NodeMapping(bump_data, renderer) if bump_data else None
        self.normal = NodeMapping(normal_data, renderer) if normal_data else None
        self.normal_extras = self._parse_extra_nodes(normal_data)

    def _parse_extra_nodes(self, normal_data):
        """Additional normal node types that share the normal mode.

        Example: the legacy Redshift ``RedshiftNormalMap`` stores its texture
        path inside the node (``tex0``) instead of taking an upstream
        connection. ``file_source`` is inherited from the merged normal mapping
        so the converter never hard-codes the texture output.
        """
        raw_extras = normal_data.get("extra_nodes", []) or []
        if not isinstance(raw_extras, list):
            return []
        defaults = {}
        if self.normal and self.normal.file_source:
            defaults["file_source"] = self.normal.file_source
        return [
            NodeMapping(extra, self.renderer, defaults=defaults)
            for extra in raw_extras
            if isinstance(extra, dict)
        ]


@dataclass(frozen=True)
class CCParameterSpec:
    name: str
    type: str
    neutral: object
    combine: str


@dataclass(frozen=True)
class CCCondition:
    attribute: str
    value: object


@dataclass(frozen=True)
class CCAccepts:
    range: tuple = None
    values: tuple = None
    requires: tuple = ()


@dataclass(frozen=True)
class CCParamMapping:
    parameter: str
    attribute: str
    type: str
    encoding: str
    algorithm: str = None
    fixed_pivot: float = None
    range: tuple = None
    period: float = None
    center: float = None
    writable: bool = True
    accepts: object = None
    derived: tuple = ()
    value: float = None
    target_only: bool = False


def _cc_switch_values_equal(actual, expected):
    if isinstance(actual, bool) or isinstance(expected, bool):
        return bool(actual) == bool(expected)
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        return abs(float(actual) - float(expected)) <= 1e-6
    return actual == expected


@dataclass(frozen=True)
class CCMode:
    id: str
    when: tuple
    unsupported_reason: str = None
    params: tuple = ()

    def matches(self, switch_values):
        for condition in self.when:
            if condition.attribute not in switch_values:
                return False
            if not _cc_switch_values_equal(
                    switch_values[condition.attribute], condition.value):
                return False
        return True


@dataclass(frozen=True)
class ColorCorrectionConfig:
    node_type: str
    renderer: str
    plugin: str
    default_target: bool
    input: str
    output: str
    target_modes: tuple
    modes: tuple
    parameters: object = None
    output_roles: object = None
    input_mask: str = ""

    def get_mode(self, mode_id):
        for mode in self.modes:
            if mode.id == mode_id:
                return mode
        return None

    @property
    def target_mode_configs(self):
        result = []
        for mode_id in self.target_modes:
            mode = self.get_mode(mode_id)
            if mode is not None:
                result.append(mode)
        return tuple(result)


@dataclass(frozen=True)
class EmissionScaleConfig:
    kind: str = "constant"
    value: float = 1.0
    node: str = ""
    node_type: str = ""
    attribute: str = ""
    default: float = None
    when_true: float = None
    when_false: float = None


class MaterialConfig:
    def __init__(self, data, filename, logger=None):
        mat_data = data.get("material", {})
        self.filename = filename
        self.log = logger or get_logger()
        self.node_type = mat_data.get("node_type", "")
        self.short_name = mat_data.get("short_name", "")
        self.uiPanel_display_name = mat_data.get("uiPanel_display_name", self.node_type)
        self.renderer = mat_data.get("renderer", "unknown")
        self.plugin = mat_data.get("plugin", "")
        #: Material output attribute used to enumerate shading engines.  Maya's
        #: generic ``outColor`` is the default; a renderer may override it via
        #: ``material.output`` in its JSON.
        self.material_output = mat_data.get("output", "outColor") or "outColor"
        self.fold_weight = tuple(mat_data.get("fold_weight", ()))
        self.limitations = tuple(mat_data.get("limitations", ()))
        self.metallic_model = dict(mat_data.get("metallic_model", {}))
        self.emission_scale = self._parse_emission_scale(
            mat_data.get("emission_scale"))
        self.emission_weight_connection_warning = mat_data.get(
            "emission_weight_connection_warning", "")

        self.attr_map = {}
        self.prerequisites = {}
        self.attr_prerequisites = {}
        self.builder_prerequisites = {}
        self.invert = {}

        prereq_section = mat_data.get("prerequisites", {})
        if prereq_section:
            if isinstance(prereq_section, dict):
                self.prerequisites = dict(prereq_section)

        # Builder-only, per-channel prerequisites (e.g. the V-Ray subsurface
        # switches).  Kept separate from ``prerequisites`` so the converter path
        # is not affected.
        builder_prereq_section = mat_data.get("builder_prerequisites", {})
        if isinstance(builder_prereq_section, dict):
            self.builder_prerequisites = dict(builder_prereq_section)

        invert_section = mat_data.get("invert", {})
        if isinstance(invert_section, dict):
            self.invert = dict(invert_section)

        for section_name, section_data in data.items():
            if section_name in ("material",):
                continue
            if not isinstance(section_data, dict):
                self.log.error(
                    f"MaterialConfig[{filename}]: section '{section_name}' is not an "
                    f"object of attribute mappings; ignored",
                    source="ConfigLoader",
                )
                continue

            section_prereqs = {}
            if isinstance(section_data, dict):
                if "prerequisites" in section_data:
                    section_prereqs = dict(section_data["prerequisites"])

            for common_attr, maya_attr in section_data.items():
                if common_attr in _NON_ATTR_SECTION_KEYS:
                    continue
                if isinstance(maya_attr, str):
                    self.attr_map[common_attr] = maya_attr

            for attr_key, prereq_val in section_prereqs.items():
                self.attr_prerequisites[attr_key] = prereq_val

        self._build_displacement_info(data)

    @staticmethod
    def _parse_emission_scale(raw):
        if raw is None:
            return EmissionScaleConfig()
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return EmissionScaleConfig(kind="constant", value=float(raw))
        if isinstance(raw, dict):
            kind = raw.get("kind")
            if kind == "number":
                return EmissionScaleConfig(
                    kind="number",
                    value=None,
                    node=raw["node"],
                    node_type=raw["node_type"],
                    attribute=raw["attribute"],
                    default=float(raw["default"]),
                )
            if kind == "switch":
                return EmissionScaleConfig(
                    kind="switch",
                    value=None,
                    node=raw["node"],
                    node_type=raw["node_type"],
                    attribute=raw["attribute"],
                    default=float(raw["default"]),
                    when_true=float(raw["when_true"]),
                    when_false=float(raw["when_false"]),
                )
        raise ValueError(f"invalid emission_scale declaration: {raw!r}")

    def get_emission_scale(self):
        return self.emission_scale

    def _build_displacement_info(self, data):
        disp_data = data.get("displacement", {})
        self.displacement_node_type = disp_data.get("node_type", "")
        self.displacement_vector_inputs = tuple(disp_data.get("vector_inputs", ()))
        self.displacement_scale = disp_data.get("displacementScale", "")
        self.displacement_texture = disp_data.get("displacementTexture", "")
        self.displacement_file_source = disp_data.get("file_source", "outAlpha")
        self.displacement_lyr_src = disp_data.get("lyr_src", "outAlpha")
        self.displacement_output = disp_data.get("output", "displacement")

    def get_maya_attr(self, common_attr):
        return self.attr_map.get(common_attr, "")

    def folds_weight(self, common_attr):
        return common_attr in self.fold_weight

    def get_prerequisites(self):
        return self.prerequisites

    def get_attr_prerequisites(self, common_attr):
        return self.attr_prerequisites.get(common_attr)

    def get_builder_prerequisites(self):
        return dict(self.builder_prerequisites)

    def get_inverts(self):
        return dict(self.invert)


class ConfigLoader:
    _CONFIG_DIR = default_config_dir()

    def __init__(self):
        self.log = get_logger()
        self._material_configs = {}
        self._common_attrs = {}
        self._bump_normal_configs = {}
        self._renderers = {}
        self._renderer_registry_valid = False
        self.cc_by_node_type = {}
        self.cc_target_by_renderer = {}
        self._cc_parameters = MappingProxyType({})
        self._builder_naming = {}
        self._color_weight_pairs = []
        self._color_space_config = {}
        self._texture_channels = {}
        #: Session-only overrides from the UI (never persisted): channel aliases
        #: that replace the configured ones, and extra file-name tokens to drop.
        self._session_aliases = {}
        self._session_ignores = []
        self._load_all()

    def _load_all(self):
        self._load_renderer_registry()
        common = self._load_common()
        if self._renderer_registry_valid:
            self._load_materials(common)
            self._load_bump_normal()
            self._load_color_correction()
        self._load_builder_naming()
        self._load_color_space()
        self._load_texture_channels()

    def _load_renderer_registry(self):
        definitions, errors = load_renderer_registry(self._CONFIG_DIR)
        for field_path, message in errors:
            location = (f"{RENDERER_REGISTRY_FILENAME}:{field_path}"
                        if field_path else RENDERER_REGISTRY_FILENAME)
            self.log.error(f"{location}: {message}", source="ConfigLoader")
        self._renderers = definitions
        self._renderer_registry_valid = not errors

    def _load_common(self):
        path = os.path.join(self._CONFIG_DIR, "material", "common.json")
        raw = self._read_json(path)
        self._color_weight_pairs = raw.get("color_weight_pairs", [])
        common_attr_groups = {}
        for group_name, group_data in raw.items():
            if isinstance(group_data, dict):
                common_attr_groups[group_name] = list(group_data.keys())

        all_attrs = []
        for attrs in common_attr_groups.values():
            all_attrs.extend(attrs)
        self._common_attrs = all_attrs
        return raw

    def _load_materials(self, common):
        mat_dir = os.path.join(self._CONFIG_DIR, "material")
        try:
            filenames = sorted(os.listdir(mat_dir))
        except Exception as exc:
            self.log.error(f"ConfigLoader: failed to list {mat_dir}: {exc}",
                           source="ConfigLoader")
            raise
        for fname in filenames:
            if fname == "common.json" or not fname.endswith(".json"):
                continue
            path = os.path.join(mat_dir, fname)
            raw = self._read_json(path)
            mat_data = raw.get("material", {}) if isinstance(raw, dict) else {}
            renderer = mat_data.get("renderer", "") if isinstance(mat_data, dict) else ""
            if not isinstance(renderer, str) or not renderer.strip():
                self.log.error(
                    f"{fname}:material.renderer: missing or empty renderer string",
                    source="ConfigLoader",
                )
                continue
            definition = self._renderers.get(renderer)
            if definition is None:
                self.log.error(
                    f"{fname}:material.renderer: unknown renderer '{renderer}'",
                    source="ConfigLoader",
                )
                continue
            if definition.native:
                self.log.error(
                    f"{fname}:material.renderer: native renderer group "
                    f"'{renderer}' cannot be used by a material",
                    source="ConfigLoader",
                )
                continue
            errors = validate_conversion_rules(fname, raw, common)
            if errors:
                # Keep the validator and other materials available. Loading
                # this entry without its rules could silently change shading.
                for issue in errors:
                    self.log.error(issue.as_text(), source="ConfigLoader")
                continue
            config = MaterialConfig(raw, fname, logger=self.log)
            existing = self._material_configs.get(config.node_type)
            if existing is not None:
                # Deterministic: the first definition (sorted file order) wins,
                # so a duplicate can never silently replace a renderer mapping.
                self.log.error(
                    f"ConfigLoader: duplicate node_type '{config.node_type}' in "
                    f"{fname}; keeping the definition from {existing.filename}",
                    source="ConfigLoader",
                )
                continue
            self._material_configs[config.node_type] = config

    def _load_bump_normal(self):
        self._bump_normal_configs = self._load_renderer_config(
            "bumpNormal.json", BumpNormalConfig
        )

    def _material_renderers(self):
        return {config.renderer for config in self._material_configs.values()}

    def _renderer_section_error(self, renderer, material_renderers):
        definition = self._renderers.get(renderer)
        if definition is None:
            return f"unknown renderer '{renderer}'"
        if not definition.native and renderer not in material_renderers:
            return f"renderer '{renderer}' has no material config"
        return ""

    def _load_color_correction(self):
        issues = validate_color_correction_files(
            self._CONFIG_DIR, renderer_definitions=self._renderers)
        if issues:
            for issue in issues:
                self.log.error(issue.as_text(), source="ConfigLoader")
            self.cc_by_node_type = {}
            self.cc_target_by_renderer = {}
            self._cc_parameters = MappingProxyType({})
            return

        cc_dir = os.path.join(self._CONFIG_DIR, "colorCorrection")
        common_raw = self._read_json(os.path.join(cc_dir, "common.json"))
        parameters = self._parse_cc_parameters(common_raw)

        by_node_type = {}
        target_by_renderer = {}
        material_renderers = self._material_renderers()
        parsed = []
        for filename in sorted(os.listdir(cc_dir)):
            if not filename.endswith(".json") or filename == "common.json":
                continue
            raw = self._read_json(os.path.join(cc_dir, filename))
            config = self._parse_cc_config(raw, parameters)
            definition = self._renderers[config.renderer]
            if not definition.native and config.renderer not in material_renderers:
                self.log.error(
                    f"{filename}:renderer: renderer '{config.renderer}' has no material config",
                    source="ConfigLoader",
                )
                self.cc_by_node_type = {}
                self.cc_target_by_renderer = {}
                self._cc_parameters = MappingProxyType({})
                return
            parsed.append(config)
        for config in parsed:
            by_node_type[config.node_type] = config
            if config.default_target:
                target_by_renderer[config.renderer] = config

        self._cc_parameters = parameters
        self.cc_by_node_type = by_node_type
        self.cc_target_by_renderer = target_by_renderer

    @staticmethod
    def _parse_cc_parameters(raw):
        parameters = {}
        for name, spec in raw["parameters"].items():
            neutral = spec.get("neutral")
            if spec["type"] == "rgb":
                neutral = tuple(float(value) for value in neutral)
            elif neutral is not None:
                neutral = float(neutral)
            parameters[name] = CCParameterSpec(
                name=name,
                type=spec["type"],
                neutral=neutral,
                combine=spec["combine"],
            )
        return MappingProxyType(parameters)

    @staticmethod
    def _parse_cc_range(range_data):
        if range_data is None:
            return None
        return tuple(
            None if value is None else float(value) for value in range_data
        )

    @staticmethod
    def _parse_cc_accepts(accepts_data):
        if accepts_data is None:
            return None
        requires = tuple(
            (name, tuple(float(value) for value in values))
            for name, values in accepts_data.get("requires", {}).items()
        )
        return CCAccepts(
            range=ConfigLoader._parse_cc_range(accepts_data.get("range")),
            values=(None if "values" not in accepts_data else tuple(
                float(value) for value in accepts_data["values"])),
            requires=requires,
        )

    @staticmethod
    def _parse_cc_config(raw, parameters):
        modes = []
        for mode_data in raw["modes"]:
            conditions = tuple(
                CCCondition(condition["attribute"], condition["value"])
                for condition in mode_data["when"]
            )
            mappings = []
            for param_data in mode_data["params"]:
                range_value = ConfigLoader._parse_cc_range(
                    param_data.get("range"))
                derived = tuple(
                    CCParamMapping(
                        parameter=item.get("parameter", param_data["parameter"]),
                        attribute=item["attribute"],
                        type=cc_derived_encoding_native_type(item["encoding"]),
                        encoding=item["encoding"],
                        range=ConfigLoader._parse_cc_range(item.get("range")),
                        value=(None if item.get("value") is None
                               else float(item["value"])),
                    )
                    for item in param_data.get("derived", ())
                )
                mapping = CCParamMapping(
                    parameter=param_data["parameter"],
                    attribute=param_data["attribute"],
                    type=cc_encoding_native_type(param_data["encoding"]),
                    encoding=param_data["encoding"],
                    algorithm=param_data.get("algorithm"),
                    fixed_pivot=(None if param_data.get("fixed_pivot") is None
                                 else float(param_data["fixed_pivot"])),
                    range=range_value,
                    period=(None if param_data.get("period") is None
                            else float(param_data["period"])),
                    center=(None if param_data.get("center") is None
                            else float(param_data["center"])),
                    writable=bool(param_data.get("writable", True)),
                    accepts=ConfigLoader._parse_cc_accepts(
                        param_data.get("accepts")),
                    derived=derived,
                    target_only=bool(param_data.get("target_only", False)),
                )
                mappings.append(mapping)
            modes.append(CCMode(
                id=mode_data["id"],
                when=conditions,
                unsupported_reason=mode_data.get("unsupported_reason"),
                params=tuple(mappings),
            ))
        return ColorCorrectionConfig(
            node_type=raw["node_type"],
            renderer=raw["renderer"],
            plugin=raw["plugin"],
            default_target=raw["default_target"],
            input=raw["input"],
            output=raw["output"],
            output_roles=MappingProxyType(dict(raw.get("output_roles", {}))),
            input_mask=raw.get("input_mask", ""),
            target_modes=tuple(raw["target_modes"]),
            modes=tuple(modes),
            parameters=parameters,
        )

    def _load_renderer_config(self, filename, config_class):
        path = os.path.join(self._CONFIG_DIR, filename)
        raw = self._read_json(path)

        common_data = raw.get("common", {})
        material_renderers = self._material_renderers()
        result = {}
        for renderer in raw:
            if renderer == "common":
                continue
            error = self._renderer_section_error(renderer, material_renderers)
            if error:
                self.log.error(f"{filename}:{renderer}: {error}",
                               source="ConfigLoader")
                continue
            renderer_data = dict(raw[renderer])
            for section_name, section_defaults in common_data.items():
                if section_name not in renderer_data:
                    renderer_data[section_name] = {}
                for k, v in section_defaults.items():
                    if k not in renderer_data[section_name]:
                        renderer_data[section_name][k] = v

            result[renderer] = config_class(renderer_data, renderer)
        return result

    @staticmethod
    def _read_json(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            get_logger().error(f"ConfigLoader: failed to load {path}: {e}")
            raise

    def get_material_config(self, node_type):
        return self._material_configs.get(node_type)

    def get_all_material_configs(self):
        return dict(self._material_configs)

    def get_color_weight_pairs(self):
        return list(self._color_weight_pairs)

    def get_weight_attr_for_common_attr(self, common_attr):
        for color_attr, weight_attr in self._color_weight_pairs:
            if color_attr == common_attr:
                return weight_attr
        return ""

    def get_common_attrs(self):
        return list(self._common_attrs)

    def get_bump_normal_config(self, renderer):
        return self._bump_normal_configs.get(renderer)

    def get_all_bn_configs(self):
        return dict(self._bump_normal_configs)

    def get_all_bn_types(self):
        types = set()
        for bn in self._bump_normal_configs.values():
            if bn.bump and bn.bump.node_type:
                types.add(bn.bump.node_type)
            if bn.normal and bn.normal.node_type:
                types.add(bn.normal.node_type)
            for extra in getattr(bn, "normal_extras", []):
                if extra.node_type:
                    types.add(extra.node_type)
        return types

    def find_bn_renderer(self, node_type):
        for r, bn in self._bump_normal_configs.items():
            if bn.bump and bn.bump.node_type == node_type:
                return r, bn.bump
            if bn.normal and bn.normal.node_type == node_type:
                return r, bn.normal
            for extra in getattr(bn, "normal_extras", []):
                if extra.node_type == node_type:
                    return r, extra
        return None, None

    def get_cc_parameters(self):
        return dict(self._cc_parameters)

    def get_cc_config_by_node_type(self, node_type):
        return self.cc_by_node_type.get(node_type)

    def get_cc_target_config(self, renderer):
        return self.cc_target_by_renderer.get(renderer)

    def get_all_cc_configs(self):
        return dict(self.cc_by_node_type)

    def get_builder_naming(self):
        return dict(self._builder_naming)

    def _load_builder_naming(self):
        path = os.path.join(self._CONFIG_DIR, "builder_naming.json")
        if not os.path.exists(path):
            return
        self._builder_naming = self._read_json(path)

    def get_display_name(self, node_type):
        config = self._material_configs.get(node_type)
        return config.uiPanel_display_name if config else node_type

    def get_renderer_name(self, node_type):
        config = self._material_configs.get(node_type)
        return config.renderer if config else "unknown"

    def get_renderer_short_name(self, renderer):
        definition = self._renderers.get(renderer)
        return definition.short_name if definition is not None else renderer

    def alpha_luminance_enabled(self, renderer):
        definition = self._renderers.get(renderer)
        return definition.alpha_is_luminance if definition is not None else True

    def get_renderer_slots(self, renderer):
        definition = self._renderers.get(renderer)
        if definition is None:
            return "surfaceShader", "displacementShader"
        return definition.surface_slot, definition.displacement_slot

    def incompatible_patterns(self, target_renderer):
        return frozenset(pattern for key, entry in self._renderers.items()
                         if key != target_renderer for pattern in entry.native_patterns)

    def get_all_cc_types(self):
        return set(self.cc_by_node_type)

    def _load_color_space(self):
        path = os.path.join(self._CONFIG_DIR, "colorSpace.json")
        if not os.path.exists(path):
            return
        self._color_space_config = self._read_json(path)

    def _load_texture_channels(self):
        path = os.path.join(self._CONFIG_DIR, "texture_channels.json")
        if not os.path.exists(path):
            return
        self._texture_channels = self._read_json(path)

    def get_texture_channels(self):
        """The ``channels`` block of ``texture_channels.json`` (single source).

        Consumed by ``core.texture.filename_match.ChannelMatcher`` so the Batch Builder
        scanner and the Colorspace name driver match file names identically.
        Session-only overrides (see :meth:`set_session_overrides`) replace the
        alias list of the channels they name.
        """
        channels = copy.deepcopy(self._texture_channels.get("channels", {}))
        for name, aliases in self._session_aliases.items():
            if name in channels:
                channels[name]["aliases"] = list(aliases)
        return channels

    def set_session_overrides(self, aliases=None, ignores=None):
        """Set session-only channel overrides (never written to disk).

        ``aliases`` maps a channel name to the alias list that replaces the
        configured one (empty values are dropped); ``ignores`` are extra tokens
        that must never be read as a channel marker (the manual counterpart of
        the set-wide common-token detection).  Consumers must rebuild their
        matcher afterwards (``TextureScanner`` /
        ``ColorSpaceMatcher.reload_name_driver``).
        """
        self._session_aliases = {
            name: list(values)
            for name, values in (aliases or {}).items() if values
        }
        self._session_ignores = [str(token).lower() for token in (ignores or [])]

    def get_session_aliases(self):
        return {name: list(values) for name, values in self._session_aliases.items()}

    def get_session_ignores(self):
        return list(self._session_ignores)

    def get_ignore_keywords(self):
        """File-name tokens marking artwork/previews, not textures."""
        return list(self._texture_channels.get("ignore_keywords", []))

    def get_color_space_config(self):
        return dict(self._color_space_config)

    def get_expanded_attribute_keywords(self):
        common_roles = self._color_space_config.get("commonAttributeRoles", {})
        expanded = {role: [normalize_keyword(k) for k in keywords]
                    for role, keywords in common_roles.items()}

        for node_type, mat_config in self._material_configs.items():
            for common_attr, maya_attr in mat_config.attr_map.items():
                if not maya_attr:
                    continue
                for role, common_attrs in common_roles.items():
                    if common_attr in common_attrs and normalize_keyword(maya_attr) not in expanded[role]:
                        expanded[role].append(normalize_keyword(maya_attr))

        return expanded
