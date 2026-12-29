import json
import math
from pathlib import Path

import pytest

from material_convert.core.config import schema as config_schema
from material_convert.core.config.loader import (
    ConfigLoader,
    EmissionScaleConfig,
    MaterialConfig,
)
from material_convert.core.conversion import attribute as attribute_module
from material_convert.core.conversion.attribute import AttributeConverter
from material_convert.core.conversion.results import TransferOutcome
from material_convert.core.conversion.rules import (
    EmissionScaleSnapshot,
    emission_ratio,
    resolve_emission_scale,
)
from material_convert.core.logger import LogLevel, Logger


class FakeUtils:
    def __init__(self):
        self.calls = []

    def node_name_from_plug(self, plug):
        return (plug or "").split(".")[0]

    def smart_connect(self, src, dst, logger=None):
        self.calls.append(("smart_connect", src, dst))
        return True


class FakeCC:
    def __init__(self):
        self.calls = []

    def transfer(self, entry, target, renderer):
        self.calls.append((entry, target, renderer))
        return TransferOutcome()


class FakeScene:
    def __init__(self):
        self.nodes = {}
        self.setting_errors = {}
        self.writes = []
        self.created = []
        self.deleted = []
        self.connections = []

    def objExists(self, plug):
        if "." not in plug:
            return plug in self.nodes
        return True

    def getAttr(self, plug, type=False):
        if type:
            if "Color" in plug or "color" in plug or plug.endswith("illumColor"):
                return "float3"
            return "float"
        if plug in self.setting_errors:
            raise self.setting_errors[plug]
        if "." in plug:
            node, attr = plug.rsplit(".", 1)
            if node in self.nodes:
                attrs = self.nodes[node]
                if attr not in attrs:
                    raise ValueError(f"No object matches name: {plug}")
                return attrs[attr]
        raise ValueError(f"No object matches name: {plug}")

    def setAttr(self, plug, *values, **kwargs):
        self.writes.append((plug, values))

    def shadingNode(self, kind, **kwargs):
        self.created.append(kind)
        return f"created_{kind}"

    def delete(self, node):
        self.deleted.append(node)

    def connectAttr(self, src, dst, force=False):
        self.connections.append(("connect", src, dst))

    def disconnectAttr(self, src, dst):
        self.connections.append(("disconnect", src, dst))

    def listHistory(self, node, pruneDagObjects=False):
        return []

    def nodeType(self, node):
        return "file"


@pytest.fixture
def scene(monkeypatch):
    fake = FakeScene()
    monkeypatch.setattr(attribute_module, "cmds", fake)
    return fake


def _conv(logger=None):
    loader = ConfigLoader()
    utils = FakeUtils()
    cc = FakeCC()
    log = logger or Logger()
    return AttributeConverter(loader, utils, cc, log), loader, utils, cc, log


def _last_write(scene, plug):
    matches = [values for target, values in scene.writes if target == plug]
    return matches[-1] if matches else None


def _independent_data(cfg, color, weight):
    data = {cfg.get_maya_attr("emissionColor"): color}
    if weight is not None:
        data[cfg.get_maya_attr("emissionWeight")] = weight
    return data


def _folded_data(cfg, color):
    return {cfg.get_maya_attr("emissionColor"): color}


def _connected(plug):
    return {"connection": {"node": plug.split(".")[0], "plug": plug}}


def _common_config():
    path = Path(__file__).resolve().parents[1] / "config" / "material" / "common.json"
    return json.loads(path.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- #
# Schema and loader
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("scale,field_fragment", [
    (float("nan"), "material.emission_scale"),
    (float("inf"), "material.emission_scale"),
    (0, "material.emission_scale"),
    (-1, "material.emission_scale"),
    (True, "material.emission_scale"),
    ("1000", "material.emission_scale"),
    (None, "material.emission_scale"),
    ([], "material.emission_scale"),
    ({"kind": "bogus"}, "material.emission_scale.kind"),
    ({"kind": "number", "node": "", "node_type": "aiOptions",
      "attribute": "nitsPerUnit", "default": 1000}, "material.emission_scale.node"),
    ({"kind": "number", "node": "n", "node_type": "aiOptions",
      "attribute": "nitsPerUnit"}, "material.emission_scale.default"),
    ({"kind": "number", "node": "n", "node_type": "aiOptions",
      "attribute": "nitsPerUnit", "default": 0}, "material.emission_scale.default"),
    ({"kind": "number", "node": "n", "node_type": "aiOptions",
      "attribute": "nitsPerUnit", "default": float("inf")},
     "material.emission_scale.default"),
    ({"kind": "number", "node": "n", "node_type": "aiOptions",
      "attribute": "nitsPerUnit", "default": 1000, "when_true": 2},
     "material.emission_scale.when_true"),
    ({"kind": "switch", "node": "n", "node_type": "RedshiftOptions",
      "attribute": "enableUnits", "when_true": 683, "default": 683},
     "material.emission_scale.when_false"),
    ({"kind": "switch", "node": "n", "node_type": "RedshiftOptions",
      "attribute": "enableUnits", "when_true": 683, "when_false": 0, "default": 683},
     "material.emission_scale.when_false"),
    ({"kind": "switch", "node": "n", "node_type": "RedshiftOptions",
      "attribute": "enableUnits", "when_true": 683, "when_false": 1000,
      "default": 500}, "material.emission_scale.default"),
    ({"kind": "switch", "node": "n", "node_type": "RedshiftOptions",
      "attribute": "enableUnits", "when_true": 683, "when_false": 1000,
      "default": 683, "extra": 1}, "material.emission_scale.extra"),
])
def test_schema_rejects_invalid_emission_scale(scale, field_fragment):
    payload = {
        "material": {
            "node_type": "testMat",
            "uiPanel_display_name": "Test",
            "renderer": "arnold",
            "emission_scale": scale,
        },
    }
    issues = config_schema.validate_conversion_rules(
        "TestMat.json", payload, _common_config())
    errors = [i for i in issues if i.level == "ERROR"]
    assert errors
    assert any(i.field_path == field_fragment for i in errors), errors


@pytest.mark.parametrize("scale", [
    None,
    1,
    2.5,
    {"kind": "number", "node": "defaultArnoldRenderOptions",
     "node_type": "aiOptions", "attribute": "nitsPerUnit", "default": 1000},
    {"kind": "switch", "node": "redshiftOptions",
     "node_type": "RedshiftOptions", "attribute": "enableUnits",
     "when_true": 683, "when_false": 1000, "default": 1000},
])
def test_schema_accepts_valid_emission_scale(scale):
    material = {
        "node_type": "testMat",
        "uiPanel_display_name": "Test",
        "renderer": "arnold",
    }
    if scale is not None:
        material["emission_scale"] = scale
    issues = config_schema.validate_conversion_rules(
        "TestMat.json", {"material": material}, _common_config())
    assert [i for i in issues if i.level == "ERROR"] == []


def test_loader_parses_shipped_emission_scale_defaults():
    loader = ConfigLoader()
    ai = loader.get_material_config("aiOpenPBRSurface")
    ai_spec = ai.emission_scale
    assert ai.get_emission_scale() is ai_spec
    assert ai_spec.kind == "number"
    assert ai_spec.node == "defaultArnoldRenderOptions"
    assert ai_spec.node_type == "aiOptions"
    assert ai_spec.attribute == "nitsPerUnit"
    assert ai_spec.default == 1000.0

    rs = loader.get_material_config("RedshiftOpenPBRMaterial")
    rs_spec = rs.emission_scale
    assert rs_spec.kind == "switch"
    assert rs_spec.node == "redshiftOptions"
    assert rs_spec.node_type == "RedshiftOptions"
    assert rs_spec.attribute == "enableUnits"
    assert rs_spec.when_true == 683.0
    assert rs_spec.when_false == 1000.0
    assert rs_spec.default == 683.0

    for node_type in ("aiStandardSurface", "PxrSurface", "RedshiftMaterial",
                      "RedshiftStandardMaterial", "VRayMtl"):
        spec = loader.get_material_config(node_type).emission_scale
        assert spec.kind == "constant"
        assert spec.value == 1.0


def test_loader_rejects_invalid_emission_scale_config(tmp_path, monkeypatch):
    mat_dir = tmp_path / "material"
    mat_dir.mkdir()
    (mat_dir / "common.json").write_text(json.dumps(_common_config()), encoding="utf-8")
    (tmp_path / "renderers.json").write_text(
        json.dumps({"renderers": {"arnold": {}}}), encoding="utf-8")
    (mat_dir / "GoodMat.json").write_text(json.dumps({
        "material": {"node_type": "GoodMat", "uiPanel_display_name": "Good",
                     "renderer": "arnold"},
    }), encoding="utf-8")
    (mat_dir / "BadMat.json").write_text(json.dumps({
        "material": {"node_type": "BadMat", "uiPanel_display_name": "Bad",
                     "renderer": "arnold",
                     "emission_scale": {"kind": "switch", "node": "n",
                                        "node_type": "T", "attribute": "a",
                                        "when_true": 683, "default": 683}},
    }), encoding="utf-8")
    cc_dir = tmp_path / "colorCorrection"
    cc_dir.mkdir()
    (cc_dir / "common.json").write_text(json.dumps({"parameters": {}}), encoding="utf-8")
    (tmp_path / "bumpNormal.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    logger = Logger()
    import material_convert.core.config.loader as loader_module
    monkeypatch.setattr(loader_module, "get_logger", lambda: logger)
    loader = ConfigLoader()
    assert loader.get_material_config("GoodMat") is not None
    assert loader.get_material_config("BadMat") is None
    errors = [r.message for r in logger.poll(0) if r.level == LogLevel.ERROR]
    assert any("BadMat.json:material.emission_scale" in message for message in errors)


# --------------------------------------------------------------------------- #
# Pure ratio and scene resolution
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("source,target,expected", [
    (1, 1, 1.0),
    (1, 1000, 1000.0),
    (1000, 1, 0.001),
    (1000, 683, 0.683),
    (683, 1000, 1000.0 / 683.0),
    (250, 1000, 4.0),
])
def test_emission_ratio_direction(source, target, expected):
    assert math.isclose(emission_ratio(source, target), expected,
                        rel_tol=1e-12, abs_tol=0.0)


@pytest.mark.parametrize("source,target", [
    (0, 1), (1, 0), (-1, 1), (1, -1),
    (float("nan"), 1), (float("inf"), 1),
    (True, 1), ("1", 1),
])
def test_emission_ratio_rejects_invalid_divisors(source, target):
    with pytest.raises(ValueError):
        emission_ratio(source, target)


def _ai_spec():
    return ConfigLoader().get_material_config("aiOpenPBRSurface").emission_scale


def _rs_spec():
    return ConfigLoader().get_material_config(
        "RedshiftOpenPBRMaterial").emission_scale


def test_resolve_constant_and_missing_defaults():
    assert resolve_emission_scale(None, lambda *a: (_ for _ in ()).throw(
        AssertionError("must not read scene"))).divisor == 1.0
    constant = EmissionScaleConfig(kind="constant", value=2.5)
    resolved = resolve_emission_scale(constant, lambda *a: ("missing", None))
    assert resolved.ok and resolved.divisor == 2.5 and resolved.origin == "constant"

    missing = lambda node, attr: ("missing", None)  # noqa: E731
    ai = resolve_emission_scale(_ai_spec(), missing)
    assert ai.ok and ai.divisor == 1000.0 and ai.origin == "default"
    assert "validated default" in ai.detail and "source=default" in ai.detail
    rs = resolve_emission_scale(_rs_spec(), missing)
    assert rs.ok and rs.divisor == 683.0 and rs.origin == "default"


def test_resolve_number_scene_value_and_invalid_values():
    spec = _ai_spec()
    resolved = resolve_emission_scale(spec, lambda n, a: ("value", 250.0))
    assert resolved.ok and resolved.divisor == 250.0
    assert resolved.origin == "scene" and "source=scene" in resolved.detail
    for bad in (0, -5, float("nan"), float("inf"), True, "250"):
        result = resolve_emission_scale(spec, lambda n, a, v=bad: ("value", v))
        assert not result.ok
        assert "not a positive finite number" in result.error


def test_resolve_switch_values_and_invalid_values():
    spec = _rs_spec()
    on = resolve_emission_scale(spec, lambda n, a: ("value", True))
    off = resolve_emission_scale(spec, lambda n, a: ("value", False))
    one = resolve_emission_scale(spec, lambda n, a: ("value", 1))
    zero = resolve_emission_scale(spec, lambda n, a: ("value", 0.0))
    assert (on.divisor, on.origin) == (683.0, "scene")
    assert (off.divisor, off.origin) == (1000.0, "scene")
    assert one.divisor == 683.0 and zero.divisor == 1000.0
    assert "enableUnits=True" in on.detail and "source=scene" in on.detail
    for bad in ("true", 2, -1, float("nan"), None):
        result = resolve_emission_scale(spec, lambda n, a, v=bad: ("value", v))
        assert not result.ok
        assert "not a boolean switch" in result.error


def test_resolve_probe_error_and_exception_are_unreliable():
    spec = _ai_spec()
    error = resolve_emission_scale(spec, lambda n, a: ("error", "read locked"))
    assert not error.ok
    assert "defaultArnoldRenderOptions.nitsPerUnit" in error.error
    assert "read locked" in error.error

    def raise_probe(node, attr):
        raise RuntimeError("query boom")

    raised = resolve_emission_scale(spec, raise_probe)
    assert not raised.ok and "query boom" in raised.error


def test_snapshot_caches_until_clear():
    calls = []
    observed = []

    def probe(node, attr):
        calls.append((node, attr))
        return "value", 250.0

    snapshot = EmissionScaleSnapshot(
        probe, on_resolved=lambda spec, res: observed.append((spec, res)))
    spec = _ai_spec()
    first = snapshot.resolve(spec)
    second = snapshot.resolve(spec)
    assert first is second and first.divisor == 250.0
    assert calls == [("defaultArnoldRenderOptions", "nitsPerUnit")]
    assert len(observed) == 1
    snapshot.clear()
    snapshot.resolve(spec)
    assert len(calls) == 2 and len(observed) == 2


# --------------------------------------------------------------------------- #
# Four representation combinations and scale behavior
# --------------------------------------------------------------------------- #

def test_independent_to_independent_scales_weights_without_clamping(scene):
    conv, loader, _utils, _cc, _log = _conv()
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("aiOpenPBRSurface")
    data = _independent_data(source,
                             {"value": (0.5, 0.25, 1.5)},
                             {"value": 5.0})
    report = conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert report.ok and not report.issues and not scene.created
    assert _last_write(scene, "mat.emissionColor") == (0.5, 0.25, 1.5)
    assert _last_write(scene, "mat.emissionLuminance") == (5000.0,)


def test_same_renderer_different_material_scales_both_ways(scene):
    conv, loader, _utils, _cc, _log = _conv()
    standard = loader.get_material_config("aiStandardSurface")
    pbr = loader.get_material_config("aiOpenPBRSurface")

    forward = conv.transfer_all(
        "mat", standard, pbr, pbr.renderer,
        _independent_data(standard, {"value": (1.0, 1.0, 1.0)},
                          {"value": 2.0}), {})
    assert forward.ok and not forward.issues
    assert _last_write(scene, "mat.emissionLuminance") == (2000.0,)

    scene.writes.clear()
    reverse = conv.transfer_all(
        "mat", pbr, standard, standard.renderer,
        _independent_data(pbr, {"value": (1.0, 1.0, 1.0)},
                          {"value": 2000.0}), {})
    assert reverse.ok and not reverse.issues
    assert _last_write(scene, "mat.emission") == (2.0,)


def test_independent_to_independent_dynamic_weight_keeps_connection(scene):
    conv, loader, utils, _cc, _log = _conv()
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("aiOpenPBRSurface")
    data = _independent_data(source, {"value": (0.2, 0.3, 0.4)},
                             _connected("remap.outValue"))
    report = conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert report.ok and not scene.created
    assert utils.calls == [("smart_connect", "remap.outValue",
                            "mat.emissionLuminance")]
    assert any("emissionWeight" in issue and "scale x1000" in issue
               and "not applied" in issue for issue in report.issues)

    scene.writes.clear()
    utils.calls.clear()
    red = loader.get_material_config("RedshiftMaterial")
    red_std = loader.get_material_config("RedshiftStandardMaterial")
    exact = conv.transfer_all(
        "mat", red, red_std, red_std.renderer,
        _independent_data(red, {"value": (0.2, 0.3, 0.4)},
                          _connected("remap.outValue")), {})
    assert exact.ok and not exact.issues and not scene.created
    assert utils.calls == [("smart_connect", "remap.outValue",
                            "mat.emission_weight")]


@pytest.mark.parametrize("src", ["aiStandardSurface", "aiOpenPBRSurface"])
def test_legacy_target_warns_for_connected_emission_weight(scene, src):
    conv, loader, utils, _, log = _conv()
    source = loader.get_material_config(src)
    target = loader.get_material_config("RedshiftMaterial")
    color = {"value": (1.0, 0.5, 0.25)}
    data = _independent_data(source, color, _connected("file1.outAlpha"))
    report = conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert report.ok and not scene.created
    assert ("smart_connect", "file1.outAlpha", "mat.emission_weight") in utils.calls
    warning = "does not support shader connections"
    assert sum(warning in issue for issue in report.issues) == 1
    assert any(record.level == LogLevel.WARN and warning in record.message
               for record in log.poll(0))
    assert any("not applied" in issue for issue in report.issues) == (src == "aiOpenPBRSurface")
    static = conv.transfer_all(
        "mat", source, target, target.renderer,
        _independent_data(source, _connected("file1.outColor"), {"value": 0.5}), {})
    assert not any(warning in issue for issue in static.issues)


@pytest.mark.parametrize("message", [" ", False, None])
def test_invalid_weight_connection_warning(message):
    key = "emission_weight_connection_warning"
    raw = {"material": {key: message}, "emission": {"emissionWeight": "weight"}}
    issues = config_schema.validate_conversion_rules("test.json", raw, _common_config())
    assert any(issue.field_path == "material." + key for issue in issues)


def test_scene_setting_values_drive_both_directions(scene):
    scene.nodes["defaultArnoldRenderOptions"] = {"nitsPerUnit": 250.0}
    conv, loader, _utils, _cc, _log = _conv()
    standard = loader.get_material_config("aiStandardSurface")
    pbr = loader.get_material_config("aiOpenPBRSurface")
    report = conv.transfer_all(
        "mat", standard, pbr, pbr.renderer,
        _independent_data(standard, {"value": (1.0, 1.0, 1.0)},
                          {"value": 2.0}), {})
    assert report.ok and not report.issues
    assert _last_write(scene, "mat.emissionLuminance") == (500.0,)

    scene.writes.clear()
    reverse = conv.transfer_all(
        "mat", pbr, standard, standard.renderer,
        _independent_data(pbr, {"value": (1.0, 1.0, 1.0)},
                          {"value": 500.0}), {})
    assert reverse.ok and not reverse.issues
    assert _last_write(scene, "mat.emission") == (2.0,)


@pytest.mark.parametrize("units_enabled,expected", [(True, 3415.0), (False, 5000.0)])
def test_redshift_switch_selects_openpbr_divisor(scene, units_enabled, expected):
    scene.nodes["redshiftOptions"] = {"enableUnits": units_enabled}
    conv, loader, _utils, _cc, _log = _conv()
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("RedshiftOpenPBRMaterial")
    report = conv.transfer_all(
        "mat", source, target, target.renderer,
        _independent_data(source, {"value": (1.0, 1.0, 1.0)},
                          {"value": 5.0}), {})
    assert report.ok and not report.issues
    assert _last_write(scene, "mat.emission_luminance") == (expected,)


def test_independent_to_folded_static_constants_and_zero(scene):
    conv, loader, _utils, _cc, _log = _conv()
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("VRayMtl")
    data = _independent_data(source, {"value": (1.0, 0.5, 0.25)},
                             {"value": 2.5})
    report = conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert report.ok and not report.issues and not scene.created
    assert _last_write(scene, "mat.illumColor") == (2.5, 1.25, 0.625)

    scene.writes.clear()
    zero = conv.transfer_all(
        "mat", source, target, target.renderer,
        _independent_data(source, _connected("tex.outColor"), {"value": 0.0}), {})
    assert zero.ok and not zero.issues
    assert _last_write(scene, "mat.illumColor") == (0, 0, 0)

    scene.writes.clear()
    black = conv.transfer_all(
        "mat", source, target, target.renderer,
        _independent_data(source, {"value": (0.0, 0.0, 0.0)}, {"value": 2.0}), {})
    assert black.ok and not black.issues
    assert _last_write(scene, "mat.illumColor") == (0, 0, 0)


def test_independent_to_folded_applies_scale_to_static_product(scene):
    conv, loader, _utils, _cc, _log = _conv()
    source = loader.get_material_config("aiOpenPBRSurface")
    target = loader.get_material_config("VRayMtl")
    data = _independent_data(source, {"value": (1.0, 0.5, 0.25)},
                             {"value": 2.5})
    report = conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert report.ok and not report.issues
    expected = tuple(channel * 2.5 / 1000.0 for channel in (1.0, 0.5, 0.25))
    assert _last_write(scene, "mat.illumColor") == expected


def test_independent_to_folded_connected_color_exact_and_loss(scene):
    conv, loader, utils, _cc, _log = _conv()
    standard = loader.get_material_config("aiStandardSurface")
    pbr = loader.get_material_config("aiOpenPBRSurface")
    target = loader.get_material_config("VRayMtl")

    exact = conv.transfer_all(
        "mat", standard, target, target.renderer,
        _independent_data(standard, _connected("tex.outColor"),
                          {"value": 1.0}), {})
    assert exact.ok and not exact.issues and not scene.created
    assert utils.calls == [("smart_connect", "tex.outColor", "mat.illumColor")]

    utils.calls.clear()
    half = conv.transfer_all(
        "mat", standard, target, target.renderer,
        _independent_data(standard, _connected("tex.outColor"),
                          {"value": 0.5}), {})
    assert half.ok and not scene.created
    assert utils.calls == [("smart_connect", "tex.outColor", "mat.illumColor")]
    assert any("emissionWeight 0.5" in issue and "not folded" in issue
               for issue in half.issues)

    utils.calls.clear()
    scaled = conv.transfer_all(
        "mat", pbr, target, target.renderer,
        _independent_data(pbr, _connected("tex.outColor"),
                          {"value": 1.0}), {})
    assert scaled.ok and not scene.created
    assert utils.calls == [("smart_connect", "tex.outColor", "mat.illumColor")]
    assert any("emission scale x0.001" in issue and "not applied" in issue
               for issue in scaled.issues)
    assert not any("emissionWeight" in issue for issue in scaled.issues)

    utils.calls.clear()
    zero = conv.transfer_all(
        "mat", standard, target, target.renderer,
        _independent_data(standard, _connected("tex.outColor"),
                          {"value": 0.0}), {})
    assert zero.ok and not zero.issues
    assert utils.calls == []
    assert _last_write(scene, "mat.illumColor") == (0, 0, 0)


def test_independent_to_folded_dynamic_weight_and_static_color(scene):
    conv, loader, utils, _cc, _log = _conv()
    pbr = loader.get_material_config("aiOpenPBRSurface")
    standard = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("VRayMtl")

    dynamic = conv.transfer_all(
        "mat", pbr, target, target.renderer,
        _independent_data(pbr, _connected("tex.outColor"),
                          _connected("anim.outValue")), {})
    assert dynamic.ok and not scene.created
    assert utils.calls == [("smart_connect", "tex.outColor", "mat.illumColor")]
    assert any("dynamic emissionWeight" in issue and "lost" in issue
               for issue in dynamic.issues)
    assert any("emission scale x0.001" in issue and "dynamic folded weight" in issue
               for issue in dynamic.issues)

    scene.writes.clear()
    static = conv.transfer_all(
        "mat", standard, target, target.renderer,
        _independent_data(standard, {"value": (0.4, 0.6, 0.8)},
                          _connected("anim.outValue")), {})
    assert static.ok and not scene.created
    assert _last_write(scene, "mat.illumColor") == (0.4, 0.6, 0.8)
    assert any("retained static color; dynamic emissionWeight" in issue
               and "lost" in issue for issue in static.issues)


def test_folded_to_independent_preserves_color_and_sets_weight_to_scale(scene):
    conv, loader, utils, _cc, _log = _conv()
    vray = loader.get_material_config("VRayMtl")
    standard = loader.get_material_config("aiStandardSurface")
    pbr = loader.get_material_config("aiOpenPBRSurface")

    report = conv.transfer_all(
        "mat", vray, standard, standard.renderer,
        _folded_data(vray, {"value": (0.4, 0.5, 0.6)}), {})
    assert report.ok and not report.issues and not scene.created
    assert _last_write(scene, "mat.emissionColor") == (0.4, 0.5, 0.6)
    assert _last_write(scene, "mat.emission") == (1.0,)

    scene.writes.clear()
    scaled = conv.transfer_all(
        "mat", vray, pbr, pbr.renderer,
        _folded_data(vray, {"value": (0.4, 0.5, 0.6)}), {})
    assert scaled.ok and not scaled.issues
    assert _last_write(scene, "mat.emissionColor") == (0.4, 0.5, 0.6)
    assert _last_write(scene, "mat.emissionLuminance") == (1000.0,)

    scene.writes.clear()
    black = conv.transfer_all(
        "mat", vray, pbr, pbr.renderer,
        _folded_data(vray, {"value": (0.0, 0.0, 0.0)}), {})
    assert black.ok and not black.issues
    assert _last_write(scene, "mat.emissionColor") == (0.0, 0.0, 0.0)
    assert _last_write(scene, "mat.emissionLuminance") == (0.0,)

    scene.writes.clear()
    utils.calls.clear()
    connected = conv.transfer_all(
        "mat", vray, pbr, pbr.renderer,
        _folded_data(vray, _connected("tex.outColor")), {})
    assert connected.ok and not connected.issues and not scene.created
    assert utils.calls == [("smart_connect", "tex.outColor", "mat.emissionColor")]
    assert _last_write(scene, "mat.emissionLuminance") == (1000.0,)


def test_folded_to_folded_scaled_static_and_connected_loss(scene):
    conv, _loader, utils, _cc, _log = _conv()
    source = MaterialConfig({
        "material": {"node_type": "FoldA", "renderer": "fake",
                     "fold_weight": ["emissionColor"], "emission_scale": 2},
        "emission": {"emissionColor": "illumColor", "emissionWeight": ""},
    }, "FoldA.json")
    target = MaterialConfig({
        "material": {"node_type": "FoldB", "renderer": "fake",
                     "fold_weight": ["emissionColor"], "emission_scale": 4},
        "emission": {"emissionColor": "illumColor", "emissionWeight": ""},
    }, "FoldB.json")

    static = conv.transfer_all(
        "mat", source, target, target.renderer,
        {"illumColor": {"value": (0.5, 1.0, 2.0)}}, {})
    assert static.ok and not static.issues and not scene.created
    assert _last_write(scene, "mat.illumColor") == (1.0, 2.0, 4.0)

    utils.calls.clear()
    connected = conv.transfer_all(
        "mat", source, target, target.renderer,
        {"illumColor": _connected("tex.outColor")}, {})
    assert connected.ok and not scene.created
    assert utils.calls == [("smart_connect", "tex.outColor", "mat.illumColor")]
    assert any("emission scale x2" in issue and "not applied" in issue
               for issue in connected.issues)


@pytest.mark.parametrize("case,value", [
    ("missing_attribute", None),
    ("read_error", RuntimeError("locked")),
    ("zero", 0.0),
    ("nan", float("nan")),
    ("string", "bad"),
    ("bool_on_number", True),
])
def test_unreliable_setting_skips_emission_writes(scene, case, value):
    if case == "read_error":
        scene.nodes["defaultArnoldRenderOptions"] = {"nitsPerUnit": 1000.0}
        scene.setting_errors["defaultArnoldRenderOptions.nitsPerUnit"] = value
    elif case == "missing_attribute":
        scene.nodes["defaultArnoldRenderOptions"] = {}
    else:
        scene.nodes["defaultArnoldRenderOptions"] = {"nitsPerUnit": value}
    log = Logger()
    conv, loader, _utils, _cc, _log = _conv(log)
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("aiOpenPBRSurface")
    data = _independent_data(source, {"value": (0.4, 0.5, 0.6)},
                             {"value": 2.0})
    report = conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert report.ok and report.issues
    assert any("skipped emission transfer" in issue
               and "defaultArnoldRenderOptions.nitsPerUnit" in issue
               for issue in report.issues)
    assert scene.created == []
    assert all(not plug.startswith("mat.emission") for plug, _values in scene.writes)
    warns = [r for r in log.poll(0) if r.level == LogLevel.WARN]
    assert any("skipped emission transfer" in r.message for r in warns)


def test_unreliable_redshift_switch_and_source_scale_skip_emission(scene):
    scene.nodes["redshiftOptions"] = {"enableUnits": "yes"}
    log = Logger()
    conv, loader, _utils, _cc, _log = _conv(log)
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("RedshiftOpenPBRMaterial")
    report = conv.transfer_all(
        "mat", source, target, target.renderer,
        _independent_data(source, {"value": (1.0, 1.0, 1.0)},
                          {"value": 3.0}), {})
    assert report.ok and report.issues
    assert any("redshiftOptions.enableUnits" in issue for issue in report.issues)
    assert all(not plug.startswith("mat.emission") for plug, _values in scene.writes)

    scene.nodes["defaultArnoldRenderOptions"] = {}
    scene.writes.clear()
    source = loader.get_material_config("aiOpenPBRSurface")
    target = loader.get_material_config("aiStandardSurface")
    report = conv.transfer_all(
        "mat", source, target, target.renderer,
        _independent_data(source, {"value": (1.0, 1.0, 1.0)},
                          {"value": 3.0}), {})
    assert report.ok and report.issues
    assert any("source defaultArnoldRenderOptions.nitsPerUnit" in issue
               for issue in report.issues)
    assert all(not plug.startswith("mat.emission") for plug, _values in scene.writes)


# --------------------------------------------------------------------------- #
# Snapshot lifecycle
# --------------------------------------------------------------------------- #

def test_snapshot_lifecycle_shared_batch_fresh_standalone_and_exception(scene):
    conv, loader, _utils, _cc, log = _conv()
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("aiOpenPBRSurface")
    data = _independent_data(source, {"value": (1.0, 1.0, 1.0)},
                             {"value": 2.0})
    original_probe = conv._probe_emission_setting
    probes = []

    def counting(node, attr):
        probes.append((node, attr))
        return original_probe(node, attr)

    conv._probe_emission_setting = counting

    conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert conv._emission_snapshot is None
    assert probes == [("defaultArnoldRenderOptions", "nitsPerUnit")]
    conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert conv._emission_snapshot is None
    assert len(probes) == 2

    conv.begin_emission_batch()
    assert conv._emission_snapshot is not None
    conv.transfer_all("mat", source, target, target.renderer, data, {})
    conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert len(probes) == 3
    assert conv._emission_snapshot is not None
    conv.end_emission_batch()
    assert conv._emission_snapshot is None
    conv.transfer_all("mat", source, target, target.renderer, data, {})
    assert len(probes) == 4

    def fail_transfer(*args, **kwargs):
        raise RuntimeError("transfer exploded")

    conv._transfer_all_impl = fail_transfer
    try:
        with pytest.raises(RuntimeError, match="transfer exploded"):
            conv.transfer_all("mat", source, target, target.renderer, data, {})
    finally:
        assert conv._emission_snapshot is None
    info = [r.message for r in log.poll(0) if r.level == LogLevel.INFO]
    assert any("source=default" in message for message in info)
