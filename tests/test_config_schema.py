"""Offline configuration schema tests."""

import json

import pytest

from material_convert.core.config import schema as config_schema
from material_convert.core.config.loader import ConfigLoader
from material_convert.core.config.renderer_registry import load_renderer_registry


def _cc_common_payload():
    return {
        "parameters": {
            "gain": {"type": "rgb", "neutral": [1.0, 1.0, 1.0], "combine": "multiply"},
            "gamma": {"type": "float", "neutral": 1.0, "combine": "single"},
            "contrast": {"type": "float", "neutral": 1.0, "combine": "single"},
            "contrast_pivot": {"type": "float", "neutral": None, "combine": "single"},
            "saturation": {"type": "float", "neutral": 1.0, "combine": "single"},
            "hue": {"type": "float", "neutral": 0.0, "combine": "single"},
        }
    }


def _cc_node_payload(node_type="aiColorCorrect", renderer="arnold", **overrides):
    payload = {
        "node_type": node_type,
        "renderer": renderer,
        "plugin": "mtoa",
        "default_target": True,
        "input": "input",
        "output": "outColor",
        "target_modes": ["default"],
        "modes": [{
            "id": "default",
            "when": [],
            "params": [
                {"parameter": "gain", "attribute": "multiply",
                 "encoding": "identity_rgb"},
            ],
        }],
    }
    payload.update(overrides)
    return payload


def _write_cc_file(tmp_path, filename, payload):
    cc_dir = tmp_path / "colorCorrection"
    cc_dir.mkdir(exist_ok=True)
    (cc_dir / filename).write_text(json.dumps(payload), encoding="utf-8")


def _write_registry(tmp_path, renderers=None, raw=None):
    payload = raw if raw is not None else {
        "renderers": renderers if renderers is not None else {"arnold": {}},
    }
    (tmp_path / "renderers.json").write_text(json.dumps(payload), encoding="utf-8")


def _write_registry_text(tmp_path, text):
    (tmp_path / "renderers.json").write_text(text, encoding="utf-8")


def _base(tmp_path):
    mat = tmp_path / "material"
    mat.mkdir(parents=True, exist_ok=True)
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
    _write_registry(tmp_path)
    (tmp_path / "bumpNormal.json").write_text(json.dumps({
        "common": {"normal": {"scale": "scale", "file_source": "outColor"}},
        "arnold": {"normal": {"node_type": "aiNormalMap", "input": "input",
                              "output": "outValue"}},
    }), encoding="utf-8")
    cc_dir = tmp_path / "colorCorrection"
    if cc_dir.exists():
        for old in cc_dir.glob("*.json"):
            old.unlink()
    _write_cc_file(tmp_path, "common.json", _cc_common_payload())
    _write_cc_file(tmp_path, "aiColorCorrect.json", _cc_node_payload())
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


def test_renderer_registry_defaults_and_optional_fields(tmp_path):
    _write_registry(tmp_path, {"minimal": {}, "full": {
        "short_name": "fu", "alpha_is_luminance": False, "native": True,
    }})

    definitions, errors = load_renderer_registry(str(tmp_path))

    assert errors == []
    assert definitions["minimal"].short_name == "minimal"
    assert definitions["minimal"].alpha_is_luminance is True
    assert definitions["minimal"].native is False
    assert definitions["full"].short_name == "fu"
    assert definitions["full"].alpha_is_luminance is False
    assert definitions["full"].native is True


@pytest.mark.parametrize("raw,field_fragment", [
    ([], ""),
    ({}, "renderers"),
    ({"renderers": []}, "renderers"),
    ({"renderers": {}}, "renderers"),
    ({"renderers": {"nova": "bad"}}, "renderers.nova"),
    ({"renderers": {"common": {}}}, "renderers.common"),
    ({"renderers": {"nova": {"extra": 1}}}, "renderers.nova.extra"),
    ({"renderers": {"nova": {"short_name": ""}}}, "renderers.nova.short_name"),
    ({"renderers": {"nova": {"short_name": 5}}}, "renderers.nova.short_name"),
    ({"renderers": {"nova": {"alpha_is_luminance": "no"}}},
     "renderers.nova.alpha_is_luminance"),
    ({"renderers": {"nova": {"native": 1}}}, "renderers.nova.native"),
    ({"renderers": {"nova": {}}, "extra": {}}, "extra"),
])
def test_renderer_registry_invalid_shapes_are_errors(
        tmp_path, raw, field_fragment):
    _write_registry(tmp_path, raw=raw)

    definitions, errors = load_renderer_registry(str(tmp_path))

    assert definitions == {}
    assert errors
    if field_fragment:
        assert any(field_fragment in path for path, _message in errors)


@pytest.mark.parametrize("raw_text,field_path,key", [
    ('{"renderers":{"arnold":{}},"renderers":{"arnold":{}}}',
     "renderers", "renderers"),
    ('{"renderers":{"nova":{"short_name":"nv"},"nova":{"short_name":"nv2"}}}',
     "renderers.nova", "nova"),
    ('{"renderers":{"nova":{"short_name":"nv","short_name":"nv"}}}',
     "renderers.nova.short_name", "short_name"),
    ('{"renderers":{"nova":{"short_name":"nv","short_name":"nv2"}}}',
     "renderers.nova.short_name", "short_name"),
    ('{"renderers":{"nova":{"alpha_is_luminance":false,'
     '"alpha_is_luminance":true}}}',
     "renderers.nova.alpha_is_luminance", "alpha_is_luminance"),
    ('{"renderers":{"nova":{"alpha_is_luminance":false,'
     '"alpha_is_luminance":false}}}',
     "renderers.nova.alpha_is_luminance", "alpha_is_luminance"),
    ('{"renderers":{"nova":{"native":true,"native":true}}}',
     "renderers.nova.native", "native"),
    ('{"renderers":{"nova":{"native":true,"native":false}}}',
     "renderers.nova.native", "native"),
    ('{"renderers":{"nova":{"extra":{"x":1,"x":2}}}}',
     "renderers.nova.extra.x", "x"),
])
def test_renderer_registry_duplicate_json_keys_are_errors(
        tmp_path, raw_text, field_path, key):
    _write_registry_text(tmp_path, raw_text)

    definitions, errors = load_renderer_registry(str(tmp_path))

    assert definitions == {}
    assert any(path == field_path
               and f"duplicate JSON key '{key}'" in message
               for path, message in errors), errors


def test_duplicate_registry_keys_report_schema_errors_without_cascade(tmp_path):
    _base(tmp_path)
    _write_registry_text(
        tmp_path,
        '{"renderers":{"arnold":{"short_name":"ai","short_name":"aa"}}}')

    errors = _errors(config_schema.run_all(str(tmp_path)))

    assert any(e.filename == "renderers.json"
               and e.field_path == "renderers.arnold.short_name"
               and "duplicate JSON key 'short_name'" in e.message
               for e in errors)
    assert not any("unknown renderer" in e.message for e in errors)


@pytest.mark.parametrize("mode,expected", [
    ("missing", "file is missing"),
    ("malformed", "invalid JSON"),
])
def test_broken_registry_does_not_cascade_unknown_renderer_errors(
        tmp_path, mode, expected):
    _base(tmp_path)
    registry = tmp_path / "renderers.json"
    if mode == "missing":
        registry.unlink()
    else:
        registry.write_text("{broken", encoding="utf-8")

    issues = config_schema.run_all(str(tmp_path))
    errors = _errors(issues)

    assert any(e.filename == "renderers.json" and expected in e.message
               for e in errors)
    assert not any("unknown renderer" in e.message for e in errors)


def test_unused_registered_and_native_group_are_allowed(tmp_path):
    _base(tmp_path)
    _write_registry(tmp_path, {
        "arnold": {},
        "unused": {},
        "maya": {"native": True},
    })
    bump_path = tmp_path / "bumpNormal.json"
    bump = json.loads(bump_path.read_text(encoding="utf-8"))
    bump["maya"] = {
        "normal": {"node_type": "bump2d", "input": "bumpValue",
                   "output": "outNormal"},
    }
    bump_path.write_text(json.dumps(bump), encoding="utf-8")

    assert config_schema.run_all(str(tmp_path)) == []


def test_native_renderer_cannot_be_used_as_material_renderer(tmp_path):
    _base(tmp_path)
    _write_registry(tmp_path, {"arnold": {}, "maya": {"native": True}})
    _write_material(tmp_path, "TestMat.json", {
        "material": {"node_type": "testMat", "uiPanel_display_name": "Test",
                     "renderer": "maya"},
    })

    errors = _errors(config_schema.run_all(str(tmp_path)))

    assert any(e.filename == "TestMat.json"
               and e.field_path == "material.renderer"
               and "native renderer group" in e.message for e in errors)


def test_unknown_renderer_references_in_bump_and_cc_are_errors(tmp_path):
    _base(tmp_path)
    bump_path = tmp_path / "bumpNormal.json"
    bump = json.loads(bump_path.read_text(encoding="utf-8"))
    bump["ghost"] = {
        "normal": {"node_type": "bump2d", "input": "bumpValue",
                   "output": "outNormal"},
    }
    bump_path.write_text(json.dumps(bump), encoding="utf-8")
    _write_cc_file(tmp_path, "GhostCC.json",
                   _cc_node_payload(node_type="GhostCC", renderer="ghost"))

    errors = _errors(config_schema.run_all(str(tmp_path)))

    assert any(e.filename == "bumpNormal.json" and e.field_path == "ghost"
               and "unknown renderer" in e.message for e in errors)
    assert any(e.filename == "GhostCC.json" and e.field_path == "renderer"
               and "unknown renderer" in e.message for e in errors)


def test_registered_non_native_sections_need_a_material_config(tmp_path):
    _base(tmp_path)
    _write_registry(tmp_path, {"arnold": {}, "redshift": {}})
    bump_path = tmp_path / "bumpNormal.json"
    bump = json.loads(bump_path.read_text(encoding="utf-8"))
    bump["redshift"] = {
        "normal": {"node_type": "bump2d", "input": "bumpValue",
                   "output": "outNormal"},
    }
    bump_path.write_text(json.dumps(bump), encoding="utf-8")
    _write_cc_file(tmp_path, "RedshiftCC.json",
                   _cc_node_payload(node_type="RedshiftCC", renderer="redshift"))

    errors = _errors(config_schema.run_all(str(tmp_path)))

    assert any(e.filename == "bumpNormal.json" and e.field_path == "redshift"
               and "has no material config" in e.message for e in errors)
    assert any(e.filename == "RedshiftCC.json" and e.field_path == "renderer"
               and "has no material config" in e.message for e in errors)


def test_multiple_materials_and_cc_nodes_per_renderer_are_allowed(tmp_path):
    _base(tmp_path)
    _write_material(tmp_path, "OtherMat.json", {
        "material": {"node_type": "otherMat", "uiPanel_display_name": "Other",
                     "renderer": "arnold"},
    })
    _write_cc_file(tmp_path, "aiColorCorrect2.json", _cc_node_payload(
        node_type="aiColorCorrect2", renderer="arnold", default_target=False))

    assert config_schema.run_all(str(tmp_path)) == []


def test_independent_cc_validation_needs_no_material_or_registry(tmp_path):
    cc_dir = tmp_path / "colorCorrection"
    cc_dir.mkdir()
    (cc_dir / "common.json").write_text(
        json.dumps(_cc_common_payload()), encoding="utf-8")
    _write_cc_file(tmp_path, "aiColorCorrect.json", _cc_node_payload())

    assert config_schema.validate_color_correction_files(str(tmp_path)) == []

    payload = _cc_node_payload()
    payload["modes"][0]["params"][0]["encoding"] = "bogus"
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)
    errors = _errors(config_schema.validate_color_correction_files(str(tmp_path)))
    assert any(e.filename == "aiColorCorrect.json"
               and e.field_path == "modes[0].params[0].encoding"
               for e in errors)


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


def _cc_errors(tmp_path):
    return _errors(config_schema.run_all(str(tmp_path)))


def _node_with_params(tmp_path, params):
    _base(tmp_path)
    payload = _cc_node_payload()
    payload["modes"][0]["params"] = params
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)


def test_cc_encoding_lookup_shared_by_schema_and_loader():
    broadcast = config_schema.CC_ENCODING_TYPES["broadcast_float"]
    assert (broadcast.native, broadcast.common) == ("float", "rgb")
    identity = config_schema.CC_ENCODING_TYPES["identity_rgb"]
    assert (identity.native, identity.common) == ("rgb", "rgb")
    assert config_schema.CC_DERIVED_ENCODING_TYPES["constant"] == "float"


def test_color_correction_requires_common_file(tmp_path):
    _base(tmp_path)
    (tmp_path / "colorCorrection" / "common.json").unlink()
    issues = config_schema.run_all(str(tmp_path))
    assert any(i.filename == "common.json" and "missing" in i.message
               for i in _errors(issues))


def test_color_correction_unknown_encoding_reports_file_and_path(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "gain", "attribute": "multiply",
         "encoding": "bogus"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.filename == "aiColorCorrect.json"
               and e.field_path == "modes[0].params[0].encoding"
               and "unknown encoding" in e.message for e in errors)


def test_color_correction_unknown_algorithm_and_rejected_metadata(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "saturation", "attribute": "saturation",
         "encoding": "identity_float", "algorithm": "bogus",
         "evidence": "verified"},
    ])
    errors = _cc_errors(tmp_path)
    paths = {(e.filename, e.field_path) for e in errors}
    assert ("aiColorCorrect.json", "modes[0].params[0].algorithm") in paths
    assert ("aiColorCorrect.json", "modes[0].params[0].evidence") in paths


def test_color_correction_writable_must_be_boolean(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "gain", "attribute": "multiply",
         "encoding": "identity_rgb", "writable": "yes"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].writable"
               and "boolean" in e.message for e in errors)

    _node_with_params(tmp_path, [
        {"parameter": "gain", "attribute": "multiply",
         "encoding": "identity_rgb", "writable": False},
    ])
    assert _cc_errors(tmp_path) == []


def test_color_correction_removed_type_fields_are_rejected(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "gain", "attribute": "multiply", "type": "rgb",
         "encoding": "identity_rgb"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].type"
               and "unknown field" in e.message for e in errors)

    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "multiply",
         "encoding": "identity_float",
         "derived": [
             {"attribute": "gain", "type": "float", "encoding": "constant",
              "value": 1.0},
         ]},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].derived[0].type"
               and "unknown field" in e.message for e in errors)


def test_color_correction_type_conflict_reports_path(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "saturation", "attribute": "saturation",
         "encoding": "identity_rgb"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].encoding"
               and "identity_rgb requires an rgb parameter" in e.message
               for e in errors)

    _node_with_params(tmp_path, [
        {"parameter": "gain", "attribute": "multiply",
         "encoding": "identity_float"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].encoding"
               and "identity_float requires a float parameter" in e.message
               for e in errors)


def test_color_correction_invalid_range_reports_path(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "gamma",
         "encoding": "identity_float", "range": [2.0, 1.0]},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].range"
               and "minimum must not exceed maximum" in e.message
               for e in errors)


def test_color_correction_linear_contrast_requires_exact_pivot(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "contrast", "attribute": "contrast",
         "encoding": "identity_float", "algorithm": "linear"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].algorithm"
               and "fixed_pivot" in e.message for e in errors)

    _node_with_params(tmp_path, [
        {"parameter": "contrast", "attribute": "contrast",
         "encoding": "identity_float", "algorithm": "linear",
         "fixed_pivot": 0.5},
        {"parameter": "contrast_pivot", "attribute": "contrastPivot",
         "encoding": "identity_float"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].fixed_pivot"
               and "both declared" in e.message for e in errors)


def test_color_correction_mode_ambiguity_and_duplicate_condition(tmp_path):
    _base(tmp_path)
    payload = _cc_node_payload()
    payload["modes"].append({"id": "other", "when": [], "params": []})
    payload["target_modes"] = ["default"]
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)
    errors = _cc_errors(tmp_path)
    assert any("ambiguous" in e.message for e in errors)

    payload = _cc_node_payload()
    payload["modes"][0]["when"] = [
        {"attribute": "xsiMode", "value": False},
        {"attribute": "xsiMode", "value": True},
    ]
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)
    errors = _cc_errors(tmp_path)
    assert any("conflicting conditions" in e.message
               and e.field_path == "modes[0].when[1].attribute" for e in errors)


def test_color_correction_invalid_target_modes(tmp_path):
    _base(tmp_path)
    payload = _cc_node_payload(target_modes=["missing"])
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "target_modes[0]"
               and "not declared" in e.message for e in errors)

    payload = _cc_node_payload(target_modes=["default", "unsupported"])
    payload["modes"].append({
        "id": "unsupported",
        "when": [{"attribute": "xsiMode", "value": True}],
        "unsupported_reason": "not safe",
        "params": [],
    })
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "target_modes[1]"
               and "unsupported" in e.message for e in errors)


def test_color_correction_filename_duplicate_and_default_target_errors(tmp_path):
    _base(tmp_path)
    _write_cc_file(tmp_path, "zzRenamed.json", _cc_node_payload())
    errors = _cc_errors(tmp_path)
    assert any(e.filename == "zzRenamed.json" and e.field_path == "node_type"
               and "does not match filename" in e.message for e in errors)
    assert any(e.filename == "zzRenamed.json" and "duplicate node_type" in e.message
               for e in errors)

    _base(tmp_path)
    payload = _cc_node_payload(default_target=False)
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)
    errors = _cc_errors(tmp_path)
    assert any("no default_target" in e.message for e in errors)

    _base(tmp_path)
    second = _cc_node_payload(node_type="altCC")
    _write_cc_file(tmp_path, "altCC.json", second)
    errors = _cc_errors(tmp_path)
    assert any("multiple default_target" in e.message for e in errors)


def test_color_correction_missing_common_reference_and_duplicates(tmp_path):
    _base(tmp_path)
    payload = _cc_node_payload()
    payload["modes"][0]["params"] = [
        {"parameter": "missingParam", "attribute": "multiply",
         "encoding": "identity_rgb"},
    ]
    _write_cc_file(tmp_path, "aiColorCorrect.json", payload)
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].parameter"
               and "not declared in common.json" in e.message for e in errors)

    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "gamma",
         "encoding": "identity_float"},
        {"parameter": "gamma", "attribute": "gamma",
         "encoding": "identity_float"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[1].parameter"
               and "duplicate mapping" in e.message for e in errors)


def test_color_correction_common_validation_errors(tmp_path):
    _base(tmp_path)
    common = _cc_common_payload()
    common["parameters"]["gain"]["combine"] = "single"
    common["parameters"]["gamma"]["neutral"] = "bad"
    common["parameters"]["hue"]["period"] = 360.0
    common["parameters"]["unknown"] = {
        "type": "float", "neutral": 1.0, "combine": "single", "extra": 1}
    _write_cc_file(tmp_path, "common.json", common)
    errors = _cc_errors(tmp_path)
    assert any(e.filename == "common.json" and e.field_path == "parameters.gain.combine"
               for e in errors)
    assert any(e.filename == "common.json" and e.field_path == "parameters.gamma.neutral"
               for e in errors)
    assert any(e.filename == "common.json" and e.field_path == "parameters.hue.period"
               and "unknown field" in e.message for e in errors)
    assert any(e.filename == "common.json" and e.field_path == "parameters.unknown.extra"
               for e in errors)


def test_color_correction_accepts_and_derived_operational_fields(tmp_path):
    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "multiply",
         "encoding": "identity_float", "range": [0.01, None],
         "accepts": {"values": [1.5, 2.0],
                     "requires": {"gain": [1.0, 1.25, 2.0]}},
         "derived": [
             {"attribute": "gain", "encoding": "constant",
              "value": 1.0, "range": [0.01, None]},
             {"attribute": "exposure", "encoding": "power",
              "parameter": "gain", "range": [-10.0, 10.0]},
         ]},
    ])
    assert _cc_errors(tmp_path) == []

    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "multiply",
         "encoding": "broadcast_float", "accepts": {}},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].accepts"
               and "must declare" in e.message for e in errors)

    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "multiply",
         "encoding": "broadcast_float",
         "accepts": {"values": [], "range": [1.0, 0.0],
                     "requires": {"missing": [1.0]}}},
    ])
    errors = _cc_errors(tmp_path)
    paths = {(e.field_path, e.message) for e in errors}
    assert any(path == "modes[0].params[0].accepts.values"
               for path, _message in paths)
    assert any(path == "modes[0].params[0].accepts.range"
               for path, _message in paths)
    assert any(path == "modes[0].params[0].accepts.requires.missing"
               for path, _message in paths)

    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "multiply",
         "encoding": "broadcast_float",
         "derived": [
             {"attribute": "gain", "encoding": "constant"},
             {"attribute": "exposure", "encoding": "power"},
             {"attribute": "add", "encoding": "bogus"},
         ]},
    ])
    errors = _cc_errors(tmp_path)
    paths = {e.field_path for e in errors}
    assert "modes[0].params[0].derived[0].value" in paths
    assert "modes[0].params[0].derived[1].parameter" in paths
    assert "modes[0].params[0].derived[2].encoding" in paths

    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "multiply",
         "encoding": "broadcast_float", "evidence": "measured"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].evidence"
               and "unknown field" in e.message for e in errors)

    _node_with_params(tmp_path, [
        {"parameter": "gamma", "attribute": "multiply",
         "encoding": "identity_float", "target_only": "yes"},
    ])
    errors = _cc_errors(tmp_path)
    assert any(e.field_path == "modes[0].params[0].target_only"
               and "boolean" in e.message for e in errors)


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
