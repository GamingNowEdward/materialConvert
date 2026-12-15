"""Offline configuration schema tests."""

import json

import pytest

from material_convert.core.config import schema as config_schema
from material_convert.core.config.loader import ConfigLoader


def _base(tmp_path):
    mat = tmp_path / "material"
    mat.mkdir(parents=True)
    (mat / "common.json").write_text(json.dumps({
        "color": {"baseColor": "baseColor"},
        "scalar": {"specularRoughness": "roughness"},
        "color_weight_pairs": [["baseColor", "baseWeight"]],
    }), encoding="utf-8")
    (mat / "TestMat.json").write_text(json.dumps({
        "material": {"node_type": "testMat", "uiPanel_display_name": "Test",
                     "renderer": "arnold"},
        "color": {"baseColor": "baseColor"},
        "scalar": {"specularRoughness": "roughness"},
    }), encoding="utf-8")
    (tmp_path / "bumpNormal.json").write_text(json.dumps({
        "common": {"normal": {"scale": "scale", "file_source": "outColor"}},
        "arnold": {"normal": {"node_type": "aiNormalMap", "input": "input",
                              "output": "outValue"}},
    }), encoding="utf-8")
    (tmp_path / "colorCorrection.json").write_text(json.dumps({
        "common": {"base": {"gamma": "gamma"}},
        "arnold": {"material": {"node_type": "aiColorCorrect", "input": "input",
                                "output": "outColor"}},
    }), encoding="utf-8")
    (tmp_path / "texture_channels.json").write_text(json.dumps({
        "extensions": [".png"],
        "channels": {"BaseColor": {"aliases": ["basecolor"],
                                   "common_attr": "baseColor", "type": "color"}},
    }), encoding="utf-8")
    (tmp_path / "builder_naming.json").write_text(json.dumps({
        "layered_colors": [[1, 1, 1]],
        "layered_blend_modes": [0],
    }), encoding="utf-8")
    return tmp_path


def _errors(issues):
    return [issue for issue in issues if issue.level == "ERROR"]


def _write_material(tmp_path, filename, payload):
    (tmp_path / "material" / filename).write_text(json.dumps(payload), encoding="utf-8")


def test_shipped_config_is_clean():
    assert config_schema.run_all() == []


def _rule_material(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "common.json", {
        "color_weight_pairs": [["baseColor", "baseWeight"]],
        "base": {"baseColor": "baseColor", "baseWeight": "baseWeight"},
        "sheen": {"amount": "amount", "width": "width", "size": "size"},
    })
    return {
        "material": {
            "node_type": "testMat", "uiPanel_display_name": "Test", "renderer": "arnold",
            "fold_weight": ["baseColor"],
            "limitations": [{"channel": "sheen", "attributes": ["width", "size"],
                             "active_when": "amount", "message": "Limited sheen."}],
        },
        "base": {"baseColor": "pigment", "baseWeight": ""},
        "sheen": {"amount": "strength", "width": "", "size": ""},
    }


def test_load_rules_on_an_unrelated_material(tmp_path, monkeypatch):
    payload = _rule_material(tmp_path)
    _write_material(tmp_path, "TestMat.json", payload)
    assert not _errors(config_schema.validate_material_files(str(tmp_path)))
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    cfg = ConfigLoader().get_material_config("testMat")
    assert cfg.folds_weight("baseColor")
    assert not cfg.folds_weight("emissionColor")
    assert cfg.limitations == tuple(payload["material"]["limitations"])
    assert "limitations" not in cfg.attr_map and "fold_weight" not in cfg.attr_map


@pytest.mark.parametrize("section,key,value,field", [
    ("material", "fold_weight", "baseColor", "fold_weight"),
    ("material", "fold_weight", ["baseColor", "baseColor"], "fold_weight[1]"),
    ("material", "fold_weight", ["unknown"], "fold_weight[0]"),
    ("base", "baseColor", "", "fold_weight[0]"),
    ("base", "baseWeight", "weight", "fold_weight[0]"),
    ("material", "limitations", {}, "limitations"),
    ("rule", "active_when", "unknown", "limitations[0].active_when"),
    ("rule", "channel", "missing", "limitations[0].channel"),
    ("rule", "attributes", ["width", "width"], "limitations[0].attributes[1]"),
    ("rule", "attributes", ["baseColor"], "limitations[0].attributes[0]"),
    ("rule", "attributes", [], "limitations[0].attributes"),
    ("rule", "message", "", "limitations[0].message"),
    ("sheen", "width", "actualWidth", "limitations[0].attributes[0]"),
])
def test_rule_errors_identify_the_file_and_field(tmp_path, section, key, value, field):
    payload = _rule_material(tmp_path)
    data = payload["material"]["limitations"][0] if section == "rule" else payload[section]
    data[key] = value
    _write_material(tmp_path, "TestMat.json", payload)
    errors = _errors(config_schema.run_all(str(tmp_path)))
    assert any(e.filename == "TestMat.json" and e.field_path == "material." + field
               for e in errors)


def test_duplicate_limit_is_rejected_at_load_time(tmp_path, monkeypatch):
    payload = _rule_material(tmp_path)
    payload["material"]["limitations"] *= 2
    _write_material(tmp_path, "TestMat.json", payload)
    _write_material(tmp_path, "Other.json", {
        "material": {"node_type": "other", "renderer": "arnold", "uiPanel_display_name": "Other"},
    })
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    assert loader.get_material_config("testMat") is None
    assert loader.get_material_config("other").limitations == ()
    assert any("TestMat.json:material.limitations[1].channel" in r.message
               for r in loader.log.poll(0) if r.level == "ERROR")


def test_missing_material_block_is_an_error(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "TestMat.json", {"color": {"baseColor": "baseColor"}})

    issues = config_schema.run_all(str(tmp_path))

    assert any("missing 'material'" in issue.message for issue in _errors(issues))


def test_unknown_renderer_is_an_error(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "TestMat.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "Test",
                     "renderer": "unreal"},
    })

    issues = config_schema.run_all(str(tmp_path))

    assert any("unknown renderer" in issue.message for issue in _errors(issues))


def test_non_object_section_is_an_error(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "TestMat.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "Test",
                     "renderer": "arnold"},
        "color": ["baseColor"],
    })

    issues = config_schema.run_all(str(tmp_path))

    assert any("section must be an object" in issue.message for issue in _errors(issues))


def test_duplicate_node_type_is_an_error(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "ZZDuplicate.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "Other",
                     "renderer": "arnold"},
    })

    issues = config_schema.run_all(str(tmp_path))

    assert any("duplicate node_type 'testMat'" in issue.message
               for issue in _errors(issues))


def test_missing_attribute_name_is_an_error(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "TestMat.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "Test",
                     "renderer": "arnold"},
        "scalar": {"specularRoughness": 5},
    })

    issues = config_schema.run_all(str(tmp_path))

    assert any("attribute mapping must be a string" in issue.message
               for issue in _errors(issues))


def test_incomplete_prerequisite_is_an_error(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "TestMat.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "Test",
                     "renderer": "arnold"},
        "scalar": {"specularRoughness": "roughness",
                   "prerequisites": {"bad": {"attribute": "x"}}},
    })

    issues = config_schema.run_all(str(tmp_path))

    assert any("missing value" in issue.message for issue in _errors(issues))


def test_unknown_common_attr_reference_is_a_warning(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "TestMat.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "Test",
                     "renderer": "arnold"},
        "color": {"ghostAttr": "ghostAttr"},
    })

    issues = config_schema.run_all(str(tmp_path))

    warnings = [i for i in issues if i.level == "WARN"]
    assert any("ghostAttr" in issue.field_path for issue in warnings)


def test_texture_channel_unknown_common_attr_is_an_error(tmp_path):
    _base(tmp_path)
    (tmp_path / "texture_channels.json").write_text(json.dumps({
        "extensions": [".png"],
        "channels": {"Bad": {"aliases": ["bad"], "common_attr": "noSuchAttr"}},
    }), encoding="utf-8")

    issues = config_schema.run_all(str(tmp_path))

    assert any("unknown common attribute 'noSuchAttr'" in issue.message
               for issue in _errors(issues))


def test_builder_naming_length_mismatch_is_an_error(tmp_path):
    _base(tmp_path)
    (tmp_path / "builder_naming.json").write_text(json.dumps({
        "layered_colors": [[1, 1, 1], [0, 0, 0]],
        "layered_blend_modes": [0],
    }), encoding="utf-8")

    issues = config_schema.run_all(str(tmp_path))

    assert any("same length" in issue.message for issue in _errors(issues))


def test_normal_space_value_must_be_a_mode_value(tmp_path):
    _base(tmp_path)
    (tmp_path / "bumpNormal.json").write_text(json.dumps({
        "common": {},
        "arnold": {"normal": {
            "node_type": "aiNormalMap", "input": "input", "output": "outValue",
            "is_normal": "inputType", "is_normal_value": [1, 2],
            "normal_space": {"tangent": 1, "object": 9},
        }},
    }), encoding="utf-8")

    issues = config_schema.run_all(str(tmp_path))

    assert any("is not part of is_normal_value" in issue.message
               for issue in _errors(issues))


def test_mode_switch_requires_paired_value(tmp_path):
    _base(tmp_path)
    (tmp_path / "bumpNormal.json").write_text(json.dumps({
        "common": {},
        "arnold": {"normal": {
            "node_type": "aiNormalMap", "input": "input", "output": "outValue",
            "is_normal": "inputType",
        }},
    }), encoding="utf-8")

    issues = config_schema.run_all(str(tmp_path))

    assert any("declared together" in issue.message for issue in _errors(issues))


def test_color_correction_requires_material_block(tmp_path):
    _base(tmp_path)
    (tmp_path / "colorCorrection.json").write_text(json.dumps({
        "common": {},
        "arnold": {"base": {"gamma": "gamma"}},
    }), encoding="utf-8")

    issues = config_schema.run_all(str(tmp_path))

    assert any("missing 'material' object" in issue.message for issue in _errors(issues))


def test_extra_nodes_require_type_and_path(tmp_path):
    _base(tmp_path)
    (tmp_path / "bumpNormal.json").write_text(json.dumps({
        "common": {},
        "arnold": {"normal": {
            "node_type": "aiNormalMap", "input": "input", "output": "outValue",
            "extra_nodes": [{"output": "out"}],
        }},
    }), encoding="utf-8")

    issues = config_schema.run_all(str(tmp_path))

    messages = " ".join(issue.message for issue in _errors(issues))
    assert "node_type" in messages and "path" in messages


def test_loader_keeps_first_duplicate_and_sorts_files(tmp_path, monkeypatch):
    from material_convert.core.config.loader import ConfigLoader
    from material_convert.core.logger import get_logger

    _base(tmp_path)
    _write_material(tmp_path, "AAAFirst.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "First",
                     "renderer": "arnold"},
    })
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))

    logger = get_logger()
    logger.poll(0)
    loader = ConfigLoader()

    kept = loader.get_material_config("testMat")
    assert kept.filename == "AAAFirst.json"  # sorted load order decides
    errors = [r for r in logger.poll(0) if "duplicate node_type" in r.message]
    assert errors
