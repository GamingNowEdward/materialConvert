import json
from pathlib import Path
import subprocess
import sys

from material_convert.core.config.loader import ConfigLoader, normalize_keyword

VALID_RENDERERS = {"arnold", "redshift", "vray"}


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
            assert cfg.get_maya_attr(essential), (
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
    cc_configs = loader.get_all_cc_configs()
    expected = {
        "maya": ("colorCorrect", [0, 360], 180),
        "arnold": ("aiColorCorrect", [-1, 1], 0),
        "redshift": ("RedshiftColorCorrection", [0, 360], 0),
        "vray": ("VRayColorCorrection", [-180, 180], 0),
    }
    for renderer, (node_type, hue_range, center) in expected.items():
        cc = cc_configs[renderer]
        assert cc.node_type == node_type
        assert cc.hue_range == hue_range
        assert cc.hue_center == center
        assert loader.identify_cc_renderer(node_type) == renderer
    # maya declares gamma="" explicitly: it stays empty, not overwritten by common
    assert cc_configs["maya"].gamma == ""
    # vray likewise keeps its explicit gamma="" (common merging only fills gaps)
    assert cc_configs["vray"].gamma == ""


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


def test_builder_naming():
    loader = ConfigLoader()
    naming = loader.get_builder_naming()
    assert naming["qss_prefix"] == "QS_"
    for key in ("material", "p2d", "file", "layered", "ramp", "cc"):
        assert naming["prefix"][key]
    assert len(naming["layered_colors"]) == len(naming["layered_blend_modes"])


def _write_temp_config(tmp_path):
    material_dir = tmp_path / "material"
    material_dir.mkdir()
    (material_dir / "common.json").write_text(json.dumps({}), encoding="utf-8")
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
    cc = {
        "common": {"base": {"gamma": "gamma"}, "color": {"hue": "hue"}},
        "mytest": {"material": {"node_type": "TestCC"}},
    }
    (tmp_path / "colorCorrection.json").write_text(json.dumps(cc), encoding="utf-8")
    return material_dir


def test_renderer_config_common_merge(tmp_path, monkeypatch):
    _write_temp_config(tmp_path)
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    bn = loader.get_bump_normal_config("mytest")
    assert bn.bump.input == "customInput"
    assert bn.bump.scale == "scale"
    assert bn.normal.scale == "scale"
    assert bn.normal.input == ""
    cc = loader.get_color_correction_config("mytest")
    assert cc.node_type == "TestCC"
    assert cc.gamma == "gamma"
    assert cc.hue == "hue"


def test_material_config_section_prerequisites(tmp_path, monkeypatch):
    material_dir = _write_temp_config(tmp_path)
    (material_dir / "TestMat.json").write_text(json.dumps({
        "material": {
            "node_type": "TestMat",
            "uiPanel_display_name": "Test",
            "renderer": "arnold",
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
        "material": {},
        "base": {"baseColor": ""},
    }), encoding="utf-8")
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    cfg = loader.get_material_config("")
    assert cfg.node_type == ""
    assert cfg.renderer == "unknown"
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
    material_dir = tmp_path / "material"
    material_dir.mkdir()
    (material_dir / "common.json").write_text(json.dumps({}), encoding="utf-8")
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
    (tmp_path / "colorCorrection.json").write_text(
        json.dumps({"common": {}, "mytest": {}}), encoding="utf-8")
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
