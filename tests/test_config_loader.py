import json
from pathlib import Path
import subprocess
import sys

import pytest

from material_convert.core.config import schema as config_schema
from material_convert.core.config.loader import ConfigLoader, normalize_keyword
from material_convert.core.config.validator import ConfigValidator
from material_convert.core.logger import LogLevel, get_logger, Logger

VALID_RENDERERS = {"arnold", "redshift", "vray", "renderman"}


def test_renderer_slot_and_pattern_defaults():
    loader = ConfigLoader()
    assert loader.get_renderer_slots("renderman") == ("rman__surface", "rman__displacement")
    assert loader.get_renderer_slots("arnold") == ("surfaceShader", "displacementShader")
    assert "PxrTexture" in loader.incompatible_patterns("arnold")
    assert "PxrTexture" not in loader.incompatible_patterns("renderman")


@pytest.mark.parametrize("key,value", [
    ("face", "specularEdgeColor"), ("exponent", "node.attr"), ("mode_value", 1.5),
    ("split", -1), ("f0", float("nan")), ("metal_power", 4.2), ("mixed_power", 0),
])
def test_reject_invalid_joint_model(key, value):
    path = Path(__file__).resolve().parents[1] / "config" / "material"
    data = json.loads((path / "PxrSurface.json").read_text(encoding="utf8"))
    common = json.loads((path / "common.json").read_text(encoding="utf8"))
    data["material"]["metallic_model"][key] = value
    issues = config_schema.validate_conversion_rules("material.json", data, common)
    assert any(i.field_path.startswith("material.metallic_model") for i in issues)


def test_conversion_rules_import_without_maya():
    # conftest installs Maya stubs for the rest of this suite. Use a fresh
    # interpreter to also catch eager imports in the package initializer.
    subprocess.run(
        [sys.executable, "-S", "-c",
         "import sys, material_convert.core.conversion.rules; from material_convert.core import ConfigLoader; "
         "ConfigLoader(); assert 'maya' not in sys.modules"],
        cwd=Path(__file__).resolve().parents[1], check=True)


def test_core_package_exports_public_api():
    from material_convert.core import (MaterialConverter, node_utils, apply_prerequisites,
                      apply_attr_prerequisites)
    from material_convert.core.conversion import converter
    from material_convert.core.scene import prerequisites

    assert MaterialConverter is converter.MaterialConverter
    assert node_utils is converter.node_utils
    assert apply_prerequisites is prerequisites.apply_prerequisites
    assert apply_attr_prerequisites is prerequisites.apply_attr_prerequisites


def test_normalize_keyword():
    assert normalize_keyword("Base_Color") == "basecolor"
    assert normalize_keyword("spec-rough") == "specrough"


def test_material_configs_satisfy_spec():
    """AGENTS.md hard rule: every material JSON must carry
    uiPanel_display_name and renderer with a valid value."""
    loader = ConfigLoader()
    configs = loader.get_all_material_configs()
    assert len(configs) >= 6
    for node_type, cfg in configs.items():
        assert cfg.uiPanel_display_name, f"{node_type}: missing uiPanel_display_name"
        assert cfg.renderer in VALID_RENDERERS, f"{node_type}: bad renderer {cfg.renderer!r}"
        assert cfg.node_type, f"{node_type}: missing node_type"
        assert cfg.attr_map, f"{node_type}: empty attr_map"


def test_material_attr_map_covers_essential_common_attrs():
    loader = ConfigLoader()
    common = loader.get_common_attrs()
    assert "baseColor" in common
    assert "specularRoughness" in common
    for cfg in loader.get_all_material_configs().values():
        for essential in ("baseColor", "specularRoughness", "metallic",
                          "opacity", "normal_bump"):
            assert cfg.get_maya_attr(essential) or (essential == "metallic" and cfg.metallic_model), (
                f"{cfg.node_type}: no mapping for {essential}"
            )


def test_displacement_defaults():
    loader = ConfigLoader()
    for cfg in loader.get_all_material_configs().values():
        assert cfg.displacement_node_type, f"{cfg.node_type}: no displacement node_type"
        assert cfg.displacement_file_source == "outAlpha", cfg.node_type
        assert cfg.displacement_lyr_src in ("outAlpha", "outColor"), cfg.node_type
        assert cfg.displacement_output, cfg.node_type


def test_prerequisites_parsed():
    loader = ConfigLoader()
    rs = loader.get_material_config("RedshiftMaterial")
    assert rs.get_prerequisites()["refl_brdf"] == {"attribute": "refl_brdf", "value": 1}
    assert rs.get_attr_prerequisites("metallic") == {
        "attribute": "refl_fresnel_mode", "value": 2
    }
    vray = loader.get_material_config("VRayMtl")
    assert vray.get_prerequisites()["roughness_mode"]["attribute"] == "useRoughness"
    assert vray.get_prerequisites()["reflection_color"]["value"] == [1, 1, 1]
    assert vray.get_attr_prerequisites("subsurfaceWeight") == {
        "attribute": "translucencyMode", "value": 6
    }


def test_invert_parsed():
    loader = ConfigLoader()
    vray = loader.get_material_config("VRayMtl")
    inverts = vray.get_inverts()
    assert inverts["specularRoughness"] == {"attribute": "useRoughness", "value": 0}
    assert inverts["coatRoughness"] == {"attribute": "useRoughness", "value": 0}
    assert inverts["fuzzRoughness"] == {"attribute": "useRoughness", "value": 0}
    # roughnessAmount is a genuine roughness and must NOT be inverted
    assert "roughness" not in inverts
    # renderers without an invert block default to empty
    assert loader.get_material_config("aiStandardSurface").get_inverts() == {}


def test_color_weight_pairs_roundtrip():
    loader = ConfigLoader()
    pairs = loader.get_color_weight_pairs()
    assert pairs
    for color_attr, weight_attr in pairs:
        assert loader.get_weight_attr_for_common_attr(color_attr) == weight_attr
    assert loader.get_weight_attr_for_common_attr("nonexistent") == ""


def test_bump_normal_configs_merged_from_common():
    loader = ConfigLoader()
    arnold = loader.get_bump_normal_config("arnold")
    assert arnold is not None
    assert arnold.bump and arnold.normal
    assert arnold.bump.input == "bumpMap"
    assert arnold.normal.scale == "strength"
    vray = loader.get_bump_normal_config("vray")
    assert vray.bump.is_material_attribute is True
    assert vray.bump.input == "bumpMap"
    assert vray.bump.is_normal == "bumpMapType"
    assert vray.bump.is_normal_value == 0


def test_normal_mode_values_cover_tangent_and_object_space():
    # Maya bumpInterp, Redshift inputType and V-Ray bumpMapType all encode
    # 1=tangent-space and 2=object-space normal; only 0 is bump.
    loader = ConfigLoader()
    for renderer in ("maya", "redshift", "vray"):
        normal = loader.get_bump_normal_config(renderer).normal
        assert normal.matches_mode_value(1) is True, renderer
        assert normal.matches_mode_value(2) is True, renderer
        assert normal.matches_mode_value(0) is False, renderer
        # writing a normal target picks the first (tangent) mode
        assert normal.effective_mode_value() == 1, renderer
    for renderer in ("redshift", "vray"):
        assert loader.get_bump_normal_config(renderer).bump.is_normal_value == 0


def test_cc_configs_and_identify():
    loader = ConfigLoader()
    parameters = loader.get_cc_parameters()
    assert set(parameters) == {
        "gain", "offset", "gamma", "contrast", "contrast_pivot", "saturation", "hue",
    }
    assert parameters["gain"].type == "rgb"
    assert parameters["gain"].neutral == (1.0, 1.0, 1.0)
    assert parameters["gain"].combine == "multiply"
    assert parameters["offset"].combine == "add"
    assert parameters["contrast_pivot"].neutral is None
    assert not hasattr(parameters["hue"], "period")

    cc_configs = loader.get_all_cc_configs()
    assert set(cc_configs) == {
        "colorCorrect", "aiColorCorrect", "RedshiftColorCorrection",
        "VRayColorCorrection", "PxrColorCorrect",
    }
    expected = {
        "maya": ("colorCorrect", "lookdevKit"),
        "arnold": ("aiColorCorrect", "mtoa"),
        "redshift": ("RedshiftColorCorrection", "redshift4maya"),
        "vray": ("VRayColorCorrection", "vrayformaya"),
        "renderman": ("PxrColorCorrect", "RenderMan_for_Maya"),
    }
    for renderer, (node_type, plugin) in expected.items():
        target = loader.get_cc_target_config(renderer)
        assert target.node_type == node_type
        assert target.renderer == renderer
        assert target.plugin == plugin
        assert target.default_target is True
        assert loader.get_cc_config_by_node_type(node_type) is target
        assert loader.cc_target_by_renderer[renderer] is target
        assert loader.cc_by_node_type[node_type] is target
    assert loader.get_all_cc_types() == set(cc_configs)

    maya = loader.get_cc_config_by_node_type("colorCorrect")
    maya_hue = maya.get_mode("default").params[-1]
    assert maya_hue.attribute == "hueShift"
    assert maya_hue.encoding == "hue_degrees"
    assert maya_hue.type == "float"
    assert maya_hue.period == 360.0
    assert maya_hue.center == 0.0
    assert maya_hue.algorithm == "unknown"

    arnold = loader.get_cc_config_by_node_type("aiColorCorrect")
    arnold_gain = [m for m in arnold.get_mode("default").params
                   if m.parameter == "gain"]
    assert [m.attribute for m in arnold_gain] == ["multiply", "exposure"]
    assert [m.encoding for m in arnold_gain] == ["identity_rgb", "pow2_stops"]
    assert [m.type for m in arnold_gain] == ["rgb", "float"]
    arnold_hue = [m for m in arnold.get_mode("default").params
                  if m.parameter == "hue"][0]
    assert arnold_hue.period == 1.0

    redshift = loader.get_cc_config_by_node_type("RedshiftColorCorrection")
    assert [mode.id for mode in redshift.modes] == ["default", "updated"]
    assert redshift.get_mode("updated").when == (
        redshift.get_mode("updated").when[0],
        redshift.get_mode("updated").when[1],
    )
    assert [(c.attribute, c.value) for c in redshift.get_mode("updated").when] == [
        ("xsiMode", False), ("updatedMode", True),
    ]
    assert redshift.get_mode("default").params[2].fixed_pivot == 0.5

    vray = loader.get_cc_config_by_node_type("VRayColorCorrection")
    assert vray.target_modes == ("advanced_gain", "standard")
    assert vray.get_mode("advanced_printer").unsupported_reason
    assert [mode.id for mode in vray.target_mode_configs] == [
        "advanced_gain", "standard",
    ]


def test_cc_writable_support_scope():
    loader = ConfigLoader()
    arnold = loader.get_cc_config_by_node_type("aiColorCorrect")
    assert all(mapping.writable for mapping in arnold.get_mode("default").params)

    redshift = loader.get_cc_config_by_node_type("RedshiftColorCorrection")
    for mode_id in ("default", "updated"):
        by_attr = {mapping.parameter: mapping
                   for mapping in redshift.get_mode(mode_id).params}
        assert by_attr["gain"].attribute == "level"
        assert by_attr["gain"].writable is True
        assert by_attr["contrast"].writable is False
        assert by_attr["hue"].writable is False
    default = {mapping.parameter: mapping
               for mapping in redshift.get_mode("default").params}
    assert default["gamma"].writable is False
    assert default["saturation"].writable is False
    updated = {mapping.parameter: mapping
               for mapping in redshift.get_mode("updated").params}
    assert updated["gamma"].writable is True
    assert updated["gamma"].accepts.values == (1.5, 2.0)
    assert updated["saturation"].writable is True
    assert updated["saturation"].accepts.range == (0.0, 1.0)

    maya = loader.get_cc_config_by_node_type("colorCorrect")
    assert all(not mapping.writable for mapping in maya.get_mode("default").params)

    vray = loader.get_cc_config_by_node_type("VRayColorCorrection")
    standard = {mapping.parameter: mapping
                for mapping in vray.get_mode("standard").params}
    assert all(mapping.writable for mapping in standard.values())
    advanced = {mapping.parameter: mapping
                for mapping in vray.get_mode("advanced_gain").params}
    assert advanced["gain"].writable is True
    assert advanced["offset"].writable is True
    assert advanced["contrast"].writable is True
    assert advanced["contrast"].encoding == "power_contrast_float"
    assert advanced["contrast"].derived[0].attribute == "adv_base"
    assert advanced["gamma"].writable is True
    assert advanced["gamma"].target_only is True
    assert advanced["gamma"].accepts.values == (1.5, 2.0)
    assert [item.attribute for item in advanced["gamma"].derived] == [
        "adv_base", "adv_brightness"]
    assert [item.type for item in advanced["gamma"].derived] == [
        "float", "float"]
    assert advanced["saturation"].writable is False
    assert advanced["hue"].writable is False
    fstops = {mapping.parameter: mapping
              for mapping in vray.get_mode("advanced_fstops").params}
    assert fstops["gain"].writable is True
    assert fstops["offset"].writable is True
    assert fstops["contrast"].writable is False
    assert fstops["saturation"].writable is False
    assert fstops["hue"].writable is False


def test_texture_channels_accessor():
    """The raw channel definitions feed the shared filename matcher."""
    loader = ConfigLoader()
    channels = loader.get_texture_channels()

    assert channels["BaseColor"]["type"] == "color"
    assert channels["Metallic"]["type"] == "float"
    assert "basecolor" in channels["BaseColor"]["aliases"]


def test_session_overrides_replace_aliases_and_add_ignores():
    loader = ConfigLoader()

    loader.set_session_overrides({"BaseColor": ["skin"]}, ["metalness"])

    channels = loader.get_texture_channels()
    assert channels["BaseColor"]["aliases"] == ["skin"]
    # untouched channels keep their configured aliases
    assert "roughness" in channels["Roughness"]["aliases"]
    assert loader.get_session_ignores() == ["metalness"]
    # ignored tokens are not the artwork ignore_keywords
    assert "metalness" not in loader.get_ignore_keywords()
    # a fresh loader (i.e. the config file) is unaffected
    assert "basecolor" in ConfigLoader().get_texture_channels()["BaseColor"]["aliases"]


def test_session_overrides_skip_empty_values_and_unknown_channels():
    loader = ConfigLoader()

    loader.set_session_overrides({"BaseColor": [], "Nope": ["x"]}, None)

    # empty values are dropped; an unknown name never reaches the channel table
    assert loader.get_session_aliases() == {"Nope": ["x"]}
    assert "Nope" not in loader.get_texture_channels()
    assert "basecolor" in loader.get_texture_channels()["BaseColor"]["aliases"]


def test_expanded_attribute_keywords():
    loader = ConfigLoader()
    expanded = loader.get_expanded_attribute_keywords()
    assert "basecolor" in expanded["srgb"]
    assert "sheencolor" in expanded["srgb"]
    assert "illumcolor" in expanded["srgb"]
    assert "metalness" in expanded["raw"]
    assert "normalcamera" in expanded["raw"]
    assert "diffuseroughness" in expanded["raw"]
    assert "geometryopacity" in expanded["raw"]
    assert "bumpmap" in expanded["raw"]


def test_find_bn_renderer():
    loader = ConfigLoader()
    renderer, mapping = loader.find_bn_renderer("bump2d")
    assert renderer == "maya"
    assert mapping.node_type == "bump2d"
    renderer, mapping = loader.find_bn_renderer("RedshiftBumpMap")
    assert renderer == "redshift"
    assert loader.find_bn_renderer("nonexistent") == (None, None)
    types = loader.get_all_bn_types()
    assert {"bump2d", "aiBump2d", "aiNormalMap", "RedshiftBumpMap"} <= types


def test_display_and_renderer_name():
    loader = ConfigLoader()
    assert loader.get_display_name("aiStandardSurface") == "Arnold Standard Surface"
    assert loader.get_display_name("nonexistent") == "nonexistent"
    assert loader.get_renderer_name("RedshiftMaterial") == "redshift"
    assert loader.get_renderer_name("nonexistent") == "unknown"


def test_renderer_metadata_from_shipped_registry_and_material_short_name():
    loader = ConfigLoader()
    assert loader.get_renderer_short_name("arnold") == "ai"
    assert loader.get_renderer_short_name("redshift") == "rs"
    assert loader.get_renderer_short_name("vray") == "vray"
    assert loader.get_renderer_short_name("maya") == "maya"
    assert loader.alpha_luminance_enabled("arnold") is True
    assert loader.alpha_luminance_enabled("redshift") is False
    assert loader.alpha_luminance_enabled("vray") is True
    assert loader.alpha_luminance_enabled("maya") is True
    # Renderer abbreviation and material naming suffix are separate configs.
    assert loader.get_material_config("aiStandardSurface").short_name == "aiStd"


def test_renderer_metadata_defaults_and_custom_short_name(tmp_path, monkeypatch):
    _write_loader_minimal(tmp_path, {
        "custom": {"short_name": "cu", "alpha_is_luminance": False},
        "plain": {},
        "native_group": {"native": True},
    })
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))

    loader = ConfigLoader()

    assert loader.get_renderer_short_name("custom") == "cu"
    assert loader.get_renderer_short_name("plain") == "plain"
    assert loader.get_renderer_short_name("native_group") == "native_group"
    assert loader.alpha_luminance_enabled("custom") is False
    assert loader.alpha_luminance_enabled("plain") is True
    assert loader.alpha_luminance_enabled("native_group") is True
    assert loader.get_all_material_configs() == {}


@pytest.mark.parametrize("case,expected", [
    ("missing", "file is missing"),
    ("malformed", "invalid JSON"),
    ("top_level", "top level must be an object"),
    ("empty", "renderers must be a non-empty object"),
    ("entry", "renderer entry must be an object"),
    ("unknown_field", "unknown field 'extra'"),
    ("field_type", "alpha_is_luminance must be a boolean"),
])
def test_broken_registry_logs_error_without_publishing(
        tmp_path, monkeypatch, case, expected):
    _write_loader_minimal(tmp_path)
    _write_material_file(tmp_path, "ValidMat.json", "ValidMat", "arnold")
    registry = tmp_path / "renderers.json"
    raw_by_case = {
        "top_level": [],
        "empty": {"renderers": {}},
        "entry": {"renderers": {"arnold": "bad"}},
        "unknown_field": {"renderers": {"arnold": {"extra": 1}}},
        "field_type": {"renderers": {"arnold": {"alpha_is_luminance": "yes"}}},
    }
    if case == "missing":
        registry.unlink()
    elif case == "malformed":
        registry.write_text("{broken", encoding="utf-8")
    else:
        registry.write_text(json.dumps(raw_by_case[case]), encoding="utf-8")

    logger = get_logger()
    logger.poll(0)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()

    assert loader.get_all_material_configs() == {}
    assert loader.get_bump_normal_config("arnold") is None
    assert loader.get_cc_target_config("arnold") is None
    errors = [r.message for r in logger.poll(0) if r.level == "ERROR"]
    assert any("renderers.json" in message and expected in message
               for message in errors)
    assert not any("unknown renderer" in message for message in errors)


@pytest.mark.parametrize("raw_text,expected_location", [
    ('{"renderers":{"arnold":{}},"renderers":{"arnold":{}}}',
     "renderers.json:renderers: duplicate JSON key 'renderers'"),
    ('{"renderers":{"arnold":{},"arnold":{}}}',
     "renderers.json:renderers.arnold: duplicate JSON key 'arnold'"),
    ('{"renderers":{"arnold":{"short_name":"ai","short_name":"ai"}}}',
     "renderers.json:renderers.arnold.short_name: duplicate JSON key 'short_name'"),
    ('{"renderers":{"arnold":{"alpha_is_luminance":false,'
     '"alpha_is_luminance":true}}}',
     "renderers.json:renderers.arnold.alpha_is_luminance: "
     "duplicate JSON key 'alpha_is_luminance'"),
])
def test_duplicate_registry_keys_log_error_without_publishing(
        tmp_path, monkeypatch, raw_text, expected_location):
    _write_loader_minimal(tmp_path, {"arnold": {}})
    _write_material_file(tmp_path, "ValidMat.json", "ValidMat", "arnold")
    (tmp_path / "texture_channels.json").write_text(json.dumps({
        "channels": {"BaseColor": {
            "aliases": ["basecolor"], "common_attr": "baseColor",
            "type": "color",
        }},
    }), encoding="utf-8")
    (tmp_path / "renderers.json").write_text(raw_text, encoding="utf-8")

    logger = get_logger()
    logger.poll(0)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()

    assert loader.get_all_material_configs() == {}
    assert loader.get_bump_normal_config("arnold") is None
    assert loader.get_cc_target_config("arnold") is None
    assert loader.get_texture_channels()["BaseColor"]["aliases"] == ["basecolor"]
    errors = [r.message for r in logger.poll(0) if r.level == "ERROR"]
    assert any(expected_location in message for message in errors), errors
    assert not any("unknown renderer" in message for message in errors)


def test_loader_withholds_materials_with_invalid_renderers(
        tmp_path, monkeypatch):
    _write_loader_minimal(tmp_path, {
        "good": {}, "maya": {"native": True},
    })
    _write_material_file(tmp_path, "GoodMat.json", "GoodMat", "good")
    _write_material_file(tmp_path, "BadUnknown.json", "BadUnknown", "unreal")
    _write_material_file(tmp_path, "BadNative.json", "BadNative", "maya")

    logger = get_logger()
    logger.poll(0)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()

    assert set(loader.get_all_material_configs()) == {"GoodMat"}
    errors = [r.message for r in logger.poll(0) if r.level == "ERROR"]
    assert any("BadUnknown.json:material.renderer" in m
               and "unknown renderer 'unreal'" in m for m in errors)
    assert any("BadNative.json:material.renderer" in m
               and "native renderer group 'maya'" in m for m in errors)


def test_loader_withholds_invalid_bump_sections(tmp_path, monkeypatch):
    _write_loader_minimal(tmp_path, {"good": {}, "other": {}})
    _write_material_file(tmp_path, "GoodMat.json", "GoodMat", "good")
    section = {"bump": {"node_type": "TestBump", "input": "input",
                        "output": "out"}}
    (tmp_path / "bumpNormal.json").write_text(json.dumps({
        "common": {},
        "good": section,
        "ghost": section,
        "other": section,
    }), encoding="utf-8")

    logger = get_logger()
    logger.poll(0)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()

    assert loader.get_bump_normal_config("good") is not None
    assert loader.get_bump_normal_config("ghost") is None
    assert loader.get_bump_normal_config("other") is None
    errors = [r.message for r in logger.poll(0) if r.level == "ERROR"]
    assert any("bumpNormal.json:ghost: unknown renderer 'ghost'" in m
               for m in errors)
    assert any("bumpNormal.json:other: renderer 'other' has no material config"
               in m for m in errors)


def test_loader_rejects_cc_dir_with_unknown_renderer_atomically(
        tmp_path, monkeypatch):
    _write_loader_minimal(tmp_path, {"good": {}})
    _write_material_file(tmp_path, "GoodMat.json", "GoodMat", "good")
    _write_cc_config_dir(tmp_path, nodes=[
        ("GoodCC.json", _cc_node_payload("GoodCC", "good")),
        ("GhostCC.json", _cc_node_payload("GhostCC", "ghost")),
    ])

    logger = get_logger()
    logger.poll(0)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()

    assert loader.cc_by_node_type == {}
    assert loader.cc_target_by_renderer == {}
    errors = [r.message for r in logger.poll(0) if r.level == "ERROR"]
    assert any("GhostCC.json:renderer: unknown renderer 'ghost'" in m
               for m in errors)


def test_loader_rejects_cc_without_material_config_atomically(
        tmp_path, monkeypatch):
    _write_loader_minimal(tmp_path, {"good": {}, "other": {}})
    _write_material_file(tmp_path, "GoodMat.json", "GoodMat", "good")
    _write_cc_config_dir(tmp_path, nodes=[
        ("GoodCC.json", _cc_node_payload("GoodCC", "good")),
        ("OtherCC.json", _cc_node_payload("OtherCC", "other")),
    ])

    logger = get_logger()
    logger.poll(0)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()

    assert loader.cc_by_node_type == {}
    assert loader.cc_target_by_renderer == {}
    errors = [r.message for r in logger.poll(0) if r.level == "ERROR"]
    assert any("OtherCC.json:renderer: renderer 'other' has no material config"
               in m for m in errors)


def _write_nova_config(config_dir):
    config_dir.mkdir()
    material_dir = config_dir / "material"
    material_dir.mkdir()
    (config_dir / "renderers.json").write_text(json.dumps({
        "renderers": {"nova": {
            "short_name": "nv", "alpha_is_luminance": False,
        }},
    }), encoding="utf-8")
    (material_dir / "common.json").write_text(json.dumps({
        "base": {"baseColor": "baseColor"},
    }), encoding="utf-8")
    (material_dir / "NovaMaterial.json").write_text(json.dumps({
        "material": {
            "node_type": "NovaMaterial",
            "plugin": "novaRender",
            "uiPanel_display_name": "Nova Material",
            "renderer": "nova",
        },
        "base": {"baseColor": "baseColor"},
    }), encoding="utf-8")
    (config_dir / "bumpNormal.json").write_text(json.dumps({
        "common": {},
        "nova": {
            "bump": {"node_type": "NovaBump", "input": "bumpValue",
                     "output": "outValue"},
            "normal": {"node_type": "NovaNormalMap", "input": "input",
                       "output": "outValue"},
        },
    }), encoding="utf-8")
    cc_dir = config_dir / "colorCorrection"
    cc_dir.mkdir()
    (cc_dir / "common.json").write_text(json.dumps({
        "parameters": {
            "gain": {"type": "rgb", "neutral": [1.0, 1.0, 1.0],
                     "combine": "multiply"},
        },
    }), encoding="utf-8")
    (cc_dir / "NovaColorCorrection.json").write_text(json.dumps({
        "node_type": "NovaColorCorrection",
        "renderer": "nova",
        "plugin": "novaRender",
        "default_target": True,
        "input": "input",
        "output": "outColor",
        "target_modes": ["default"],
        "modes": [{
            "id": "default",
            "when": [],
            "params": [{
                "parameter": "gain", "attribute": "gain",
                "encoding": "identity_rgb",
            }],
        }],
    }), encoding="utf-8")
    (config_dir / "texture_channels.json").write_text(json.dumps({
        "extensions": [".png"],
        "channels": {"BaseColor": {
            "aliases": ["basecolor"], "common_attr": "baseColor",
            "type": "color",
        }},
    }), encoding="utf-8")
    (config_dir / "builder_naming.json").write_text(json.dumps({
        "layered_colors": [[1, 1, 1]],
        "layered_blend_modes": [0],
    }), encoding="utf-8")
    return config_dir


def test_virtual_new_renderer_needs_only_json_configuration(
        tmp_path, monkeypatch):
    config_dir = _write_nova_config(tmp_path / "config")

    assert config_schema.run_all(str(config_dir)) == []

    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(config_dir))
    loader = ConfigLoader()

    material = loader.get_material_config("NovaMaterial")
    assert material is not None
    assert material.renderer == "nova"
    assert loader.get_all_material_configs()["NovaMaterial"] is material
    assert loader.get_display_name("NovaMaterial") == "Nova Material"
    assert loader.get_renderer_short_name("nova") == "nv"
    assert loader.alpha_luminance_enabled("nova") is False
    assert loader.get_bump_normal_config("nova").bump.node_type == "NovaBump"
    assert loader.get_cc_target_config("nova").node_type == "NovaColorCorrection"

    class MissingPluginCmds:
        def pluginInfo(self, plugin, query=True, loaded=True):
            return False

        def loadPlugin(self, plugin):
            raise RuntimeError("plugin missing")

    validator = ConfigValidator(
        loader=loader, cmds_module=MissingPluginCmds(), logger=Logger())
    _results, summary = validator.validate_all()
    assert summary["error"] == 0
    assert summary["warn"] == 0
    assert summary["skip"] >= 1

    registry_path = config_dir / "renderers.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    del registry["renderers"]["nova"]["short_name"]
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    fallback_loader = ConfigLoader()
    assert fallback_loader.get_renderer_short_name("nova") == "nova"
    assert fallback_loader.alpha_luminance_enabled("nova") is False

    material_path = config_dir / "material" / "NovaMaterial.json"
    payload = json.loads(material_path.read_text(encoding="utf-8"))
    payload["material"]["renderer"] = "novaa"
    material_path.write_text(json.dumps(payload), encoding="utf-8")
    errors = [issue for issue in config_schema.run_all(str(config_dir))
              if issue.level == "ERROR"]
    assert any(issue.filename == "NovaMaterial.json"
               and issue.field_path == "material.renderer"
               and "unknown renderer 'novaa'" in issue.message
               for issue in errors)


def test_virtual_validator_uses_same_config_directory(tmp_path, monkeypatch):
    config_dir = _write_nova_config(tmp_path / "config")
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(config_dir))
    loader = ConfigLoader()
    loader._CONFIG_DIR = str(config_dir)
    decoy = tmp_path / "decoy-config"
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(decoy))
    monkeypatch.setattr(config_schema, "default_config_dir", lambda: str(decoy))

    class LoadedPluginCmds:
        def pluginInfo(self, plugin, query=True, loaded=True):
            return True

        def loadPlugin(self, plugin):
            raise AssertionError("loaded plugin should not need loading")

        def shadingNode(self, node_type, **kwargs):
            return f"tmp_{node_type}"

        def attributeQuery(self, attr, node=None, exists=False,
                           attributeType=False, **kwargs):
            if exists:
                return True
            if attributeType:
                return "float3" if attr == "gain" else "float"
            return True

        def objExists(self, node):
            return True

        def delete(self, node):
            return None

    validator = ConfigValidator(
        loader=loader, cmds_module=LoadedPluginCmds(), logger=Logger())
    results, summary = validator.validate_all()
    assert summary["error"] == 0
    assert summary["warn"] == 0
    assert any(r.scope == "bumpNormal/nova.bump"
               and r.level == LogLevel.OK
               and "input -> 'bumpValue'" in r.detail
               for r in results), results
    assert validator._read_raw("bumpNormal.json")["nova"]["bump"]["node_type"] == "NovaBump"

    (config_dir / "material" / "BrokenMaterial.json").write_text(json.dumps({
        "material": {
            "node_type": "BrokenMaterial",
            "renderer": "nova",
        },
    }), encoding="utf-8")
    results_broken, summary_broken = validator.validate_all()
    errors = [r for r in results_broken if r.level == LogLevel.ERROR]
    assert summary_broken["error"] >= 1
    assert any(r.scope == "config/BrokenMaterial.json"
               and "material.uiPanel_display_name" in r.detail
               for r in errors), errors


def test_registered_unused_nova_alone_is_valid(tmp_path):
    config_dir = tmp_path / "unused"
    material_dir = config_dir / "material"
    material_dir.mkdir(parents=True)
    (config_dir / "renderers.json").write_text(json.dumps({
        "renderers": {"nova": {}},
    }), encoding="utf-8")
    (material_dir / "common.json").write_text("{}", encoding="utf-8")
    (config_dir / "bumpNormal.json").write_text(
        json.dumps({"common": {}}), encoding="utf-8")
    cc_dir = config_dir / "colorCorrection"
    cc_dir.mkdir()
    (cc_dir / "common.json").write_text(
        json.dumps({"parameters": {}}), encoding="utf-8")
    (config_dir / "texture_channels.json").write_text(
        json.dumps({"channels": {}}), encoding="utf-8")
    (config_dir / "builder_naming.json").write_text(json.dumps({
        "layered_colors": [], "layered_blend_modes": [],
    }), encoding="utf-8")

    assert config_schema.run_all(str(config_dir)) == []


def test_builder_naming():
    loader = ConfigLoader()
    naming = loader.get_builder_naming()
    assert naming["qss_prefix"] == "QS_"
    for key in ("material", "p2d", "file", "layered", "ramp", "cc"):
        assert naming["prefix"][key]
    assert len(naming["layered_colors"]) == len(naming["layered_blend_modes"])


def _write_loader_temp_config(tmp_path, renderers=None):
    (tmp_path / "renderers.json").write_text(json.dumps({
        "renderers": renderers if renderers is not None else {"mytest": {}},
    }), encoding="utf-8")


def _write_loader_minimal(tmp_path, renderers=None):
    material_dir = tmp_path / "material"
    material_dir.mkdir()
    (material_dir / "common.json").write_text(json.dumps({}), encoding="utf-8")
    cc_dir = tmp_path / "colorCorrection"
    cc_dir.mkdir()
    (cc_dir / "common.json").write_text(
        json.dumps({"parameters": {}}), encoding="utf-8")
    (tmp_path / "bumpNormal.json").write_text("{}", encoding="utf-8")
    _write_loader_temp_config(tmp_path, renderers)


def _write_material_file(tmp_path, filename, node_type, renderer):
    (tmp_path / "material" / filename).write_text(json.dumps({
        "material": {
            "node_type": node_type,
            "uiPanel_display_name": node_type,
            "renderer": renderer,
        },
        "base": {"baseColor": "baseColor"},
    }), encoding="utf-8")
    return node_type


def _write_temp_config(tmp_path):
    _write_loader_temp_config(tmp_path)
    material_dir = tmp_path / "material"
    material_dir.mkdir()
    (material_dir / "common.json").write_text(json.dumps({}), encoding="utf-8")
    (material_dir / "TestMat.json").write_text(json.dumps({
        "material": {
            "node_type": "TestMat",
            "uiPanel_display_name": "Test",
            "renderer": "mytest",
        },
        "base": {"baseColor": "baseColor"},
    }), encoding="utf-8")
    bn = {
        "common": {
            "bump": {"scale": "scale",
                     "file_source": "outAlpha", "default_scale": 0.1},
            "normal": {"scale": "scale",
                       "file_source": "outColor", "default_scale": 1.0},
        },
        "mytest": {
            "bump": {"node_type": "TestBump", "input": "customInput",
                     "is_material_attribute": False},
            "normal": {"node_type": "TestNormal"},
        },
    }
    (tmp_path / "bumpNormal.json").write_text(json.dumps(bn), encoding="utf-8")
    _write_cc_config_dir(tmp_path)
    return material_dir


def _cc_common_payload():
    return {
        "parameters": {
            "gain": {"type": "rgb", "neutral": [1.0, 1.0, 1.0],
                     "combine": "multiply"},
            "gamma": {"type": "float", "neutral": 1.0, "combine": "single"},
        }
    }


def _cc_node_payload(node_type="TestCC", renderer="mytest",
                     default_target=True, plugin="testPlugin"):
    return {
        "node_type": node_type,
        "renderer": renderer,
        "plugin": plugin,
        "default_target": default_target,
        "input": "input",
        "output": "outColor",
        "target_modes": ["default"] if default_target else [],
        "modes": [{
            "id": "default",
            "when": [],
            "params": [
                {"parameter": "gain", "attribute": "gain",
                 "encoding": "broadcast_float"},
                {"parameter": "gamma", "attribute": "gamma",
                 "encoding": "identity_float"},
            ],
        }],
    }


def _write_cc_config_dir(tmp_path, nodes=None, common=None):
    cc_dir = tmp_path / "colorCorrection"
    cc_dir.mkdir(exist_ok=True)
    for old in cc_dir.glob("*.json"):
        old.unlink()
    (cc_dir / "common.json").write_text(
        json.dumps(common if common is not None else _cc_common_payload()),
        encoding="utf-8")
    items = nodes if nodes is not None else [("TestCC.json", _cc_node_payload())]
    for filename, payload in items:
        (cc_dir / filename).write_text(json.dumps(payload), encoding="utf-8")
    return cc_dir


def test_renderer_config_common_merge(tmp_path, monkeypatch):
    _write_temp_config(tmp_path)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    bn = loader.get_bump_normal_config("mytest")
    assert bn.bump.input == "customInput"
    assert bn.bump.scale == "scale"
    assert bn.normal.scale == "scale"
    assert bn.normal.input == ""
    cc = loader.get_cc_target_config("mytest")
    assert cc.node_type == "TestCC"
    assert [m.parameter for m in cc.get_mode("default").params] == ["gain", "gamma"]
    assert loader.get_cc_target_config("mytest").get_mode("default").params[0].writable is True
    assert cc.get_mode("default").params[0].attribute == "gain"


def test_cc_config_writable_parsed_and_defaulted(tmp_path, monkeypatch):
    _write_temp_config(tmp_path)
    payload = _cc_node_payload()
    payload["modes"][0]["params"][0]["writable"] = False
    _write_cc_config_dir(tmp_path, nodes=[("TestCC.json", payload)])
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    config = loader.get_cc_target_config("mytest")
    assert config.get_mode("default").params[0].writable is False
    assert config.get_mode("default").params[1].writable is True


def test_cc_config_invalid_writable_rejected(tmp_path, monkeypatch):
    _write_temp_config(tmp_path)
    payload = _cc_node_payload()
    payload["modes"][0]["params"][0]["writable"] = "yes"
    _write_cc_config_dir(tmp_path, nodes=[("TestCC.json", payload)])
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    assert loader.cc_by_node_type == {}
    assert loader.cc_target_by_renderer == {}


def test_cc_dual_index_same_renderer_and_non_default_source(tmp_path, monkeypatch):
    _write_temp_config(tmp_path)
    _write_loader_temp_config(tmp_path, {"mytest": {}, "shared": {}})
    (tmp_path / "material" / "SharedMat.json").write_text(json.dumps({
        "material": {
            "node_type": "SharedMat",
            "uiPanel_display_name": "Shared",
            "renderer": "shared",
        },
    }), encoding="utf-8")
    _write_cc_config_dir(tmp_path, nodes=[
        ("ZZDefault.json", _cc_node_payload("ZZDefault", "shared", True)),
        ("AACustom.json", _cc_node_payload("AACustom", "shared", False)),
    ])
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    assert set(loader.cc_by_node_type) == {"ZZDefault", "AACustom"}
    assert loader.cc_target_by_renderer["shared"].node_type == "ZZDefault"
    assert loader.get_cc_config_by_node_type("AACustom").default_target is False
    assert "AACustom" in loader.get_all_cc_types()
    assert loader.get_cc_target_config("shared").node_type == "ZZDefault"

    import material_convert.core.config.loader as loader_module
    original_listdir = loader_module.os.listdir

    def reversed_listdir(path):
        return list(reversed(original_listdir(path)))

    monkeypatch.setattr(loader_module.os, "listdir", reversed_listdir)
    swapped = ConfigLoader()
    assert swapped.cc_target_by_renderer["shared"].node_type == "ZZDefault"
    assert set(swapped.cc_by_node_type) == {"ZZDefault", "AACustom"}


def test_cc_invalid_directory_is_rejected_atomically(tmp_path, monkeypatch):
    from material_convert.core.logger import get_logger

    _write_temp_config(tmp_path)
    node = _cc_node_payload()
    node["modes"][0]["params"][0]["encoding"] = "bogus"
    _write_cc_config_dir(tmp_path, nodes=[("TestCC.json", node)])
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    logger = get_logger()
    logger.poll(0)
    loader = ConfigLoader()
    assert loader.cc_by_node_type == {}
    assert loader.cc_target_by_renderer == {}
    assert loader.get_cc_parameters() == {}
    errors = [r for r in logger.poll(0) if r.level == "ERROR"]
    assert any("TestCC.json:modes[0].params[0].encoding" in r.message
               for r in errors)


def test_cc_duplicate_type_filename_and_missing_common_param(tmp_path, monkeypatch):
    _write_temp_config(tmp_path)
    _write_cc_config_dir(tmp_path, nodes=[
        ("TestCC.json", _cc_node_payload()),
        ("Renamed.json", _cc_node_payload()),
    ])
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    assert ConfigLoader().cc_by_node_type == {}

    node = _cc_node_payload()
    node["modes"][0]["params"][0]["parameter"] = "missingParam"
    _write_cc_config_dir(tmp_path, nodes=[("TestCC.json", node)])
    assert ConfigLoader().cc_by_node_type == {}

    _write_cc_config_dir(tmp_path, nodes=[
        ("TestCC.json", _cc_node_payload(default_target=False)),
    ])
    assert ConfigLoader().cc_by_node_type == {}

    _write_cc_config_dir(tmp_path, nodes=[
        ("TestCC.json", _cc_node_payload("TestCC", "mytest", True)),
        ("Other.json", _cc_node_payload("Other", "mytest", True)),
    ])
    assert ConfigLoader().cc_by_node_type == {}


def test_material_config_section_prerequisites(tmp_path, monkeypatch):
    material_dir = _write_temp_config(tmp_path)
    (material_dir / "TestMat.json").write_text(json.dumps({
        "material": {
            "node_type": "TestMat",
            "uiPanel_display_name": "Test",
            "renderer": "mytest",
            "prerequisites": {"a": {"attribute": "attrA", "value": 1}},
        },
        "base": {
            "baseColor": "baseColor",
            "prerequisites": {"baseColor": {"attribute": "attrB", "value": [1, 0, 0]}},
        },
        "displacement": {"node_type": "disp", "displacementTexture": "in"},
    }), encoding="utf-8")
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    cfg = loader.get_material_config("TestMat")
    assert cfg.get_prerequisites() == {"a": {"attribute": "attrA", "value": 1}}
    assert cfg.get_attr_prerequisites("baseColor") == {
        "attribute": "attrB", "value": [1, 0, 0]
    }
    assert cfg.get_maya_attr("baseColor") == "baseColor"
    assert cfg.displacement_node_type == "disp"
    assert cfg.displacement_file_source == "outAlpha"
    assert cfg.displacement_output == "displacement"


def test_material_config_defaults(tmp_path, monkeypatch):
    material_dir = _write_temp_config(tmp_path)
    (material_dir / "Bare.json").write_text(json.dumps({
        "material": {"renderer": "mytest"},
        "base": {"baseColor": ""},
    }), encoding="utf-8")
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    cfg = loader.get_material_config("")
    assert cfg.node_type == ""
    assert cfg.renderer == "mytest"
    assert cfg.uiPanel_display_name == ""
    assert cfg.get_maya_attr("baseColor") == ""


def test_bn_extra_nodes_redshift_normal():
    loader = ConfigLoader()
    rs = loader.get_bump_normal_config("redshift")
    assert len(rs.normal_extras) == 1
    extra = rs.normal_extras[0]
    assert extra.node_type == "RedshiftNormalMap"
    assert extra.path == "tex0"
    assert extra.output == "outDisplacementVector"
    assert extra.scale == "scale"
    # file_source inherited from the merged normal segment
    assert extra.file_source == rs.normal.file_source == "outColor"
    # node discovery
    assert "RedshiftNormalMap" in loader.get_all_bn_types()
    renderer, mapping = loader.find_bn_renderer("RedshiftNormalMap")
    assert renderer == "redshift"
    assert mapping is extra
    # shared type still resolves to its own segment (extra must not shadow it)
    renderer, mapping = loader.find_bn_renderer("RedshiftBumpMap")
    assert renderer == "redshift"
    assert mapping.node_type == "RedshiftBumpMap"
    # other renderers declare no extras
    for renderer in ("arnold", "vray", "maya"):
        assert loader.get_bump_normal_config(renderer).normal_extras == []


def _write_extra_bn_config(tmp_path, extra_nodes, normal_file_source="outAlpha"):
    _write_loader_temp_config(tmp_path)
    material_dir = tmp_path / "material"
    material_dir.mkdir()
    (material_dir / "common.json").write_text(json.dumps({}), encoding="utf-8")
    (material_dir / "TestMat.json").write_text(json.dumps({
        "material": {
            "node_type": "TestMat",
            "uiPanel_display_name": "Test",
            "renderer": "mytest",
        },
    }), encoding="utf-8")
    bn = {
        "common": {
            "bump": {"scale": "scale", "file_source": "outAlpha", "default_scale": 0.1},
            "normal": {"scale": "scale", "file_source": "outColor", "default_scale": 1.0},
        },
        "mytest": {
            "bump": {"node_type": "TestBump", "input": "bumpValue"},
            "normal": {
                "node_type": "TestNormal",
                "input": "input",
                "output": "out",
                "scale": "scale",
                "file_source": normal_file_source,
                "extra_nodes": extra_nodes,
            },
        },
    }
    (tmp_path / "bumpNormal.json").write_text(json.dumps(bn), encoding="utf-8")
    _write_cc_config_dir(tmp_path)
    return material_dir


def test_bn_extra_nodes_file_source_inherited(tmp_path, monkeypatch):
    _write_extra_bn_config(tmp_path, [
        {"node_type": "TestLegacy", "path": "tex0", "output": "outVec", "scale": "scale"},
    ], normal_file_source="outAlpha")
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    extra = loader.get_bump_normal_config("mytest").normal_extras[0]
    assert extra.file_source == "outAlpha"
    assert extra.path == "tex0"
    assert extra.output == "outVec"


def test_bn_extra_nodes_missing_node_type(tmp_path, monkeypatch):
    _write_extra_bn_config(tmp_path, [{"path": "tex0"}])
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    extras = loader.get_bump_normal_config("mytest").normal_extras
    assert len(extras) == 1
    assert extras[0].node_type == ""
    # an empty node_type must not leak into the discovery set
    assert "" not in loader.get_all_bn_types()

def test_vray_sss_switches_are_declared():
    """The Builder enables the V-Ray new SSS mode (translucencyMode = 6)."""
    from material_convert.core.config.loader import ConfigLoader

    vray = ConfigLoader().get_material_config("VRayMtl")

    assert vray.get_builder_prerequisites()["subsurfaceColor"] == {
        "attribute": "translucencyMode", "value": 6}
    # the Convert path enables the same mode through the weight channel
    assert vray.get_attr_prerequisites("subsurfaceColor") is None
    assert vray.get_attr_prerequisites("subsurfaceWeight") == {
        "attribute": "translucencyMode", "value": 6}


def test_normal_space_mapping_round_trips():
    """normal_space provides an explicit space -> switch-value mapping (config-driven)."""
    from material_convert.core.config.loader import ConfigLoader

    loader = ConfigLoader()
    maya_normal = loader.get_bump_normal_config("maya").normal
    assert maya_normal.supported_spaces == {"tangent", "object"}
    assert maya_normal.mode_value_for_space("tangent") == 1
    assert maya_normal.mode_value_for_space("object") == 2
    assert maya_normal.space_for_value(2) == "object"
    assert maya_normal.space_for_value(0) is None
    assert maya_normal.mode_value_for_space(None) is None

    for renderer in ("redshift", "vray"):
        mapping = loader.get_bump_normal_config(renderer).normal
        assert mapping.mode_value_for_space("object") == 2


def test_normal_space_absent_means_tangent_only():
    from material_convert.core.config.loader import ConfigLoader

    arnold_normal = ConfigLoader().get_bump_normal_config("arnold").normal
    assert arnold_normal.supported_spaces == set()
    assert arnold_normal.mode_value_for_space("object") is None
    # an unknown space must never be silently written
    assert arnold_normal.mode_value_for_space("tangent") is None
