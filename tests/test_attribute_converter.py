import json

import pytest

from material_convert.core.config.loader import ConfigLoader, MaterialConfig
from material_convert.core.conversion import attribute as attribute_module
from material_convert.core.conversion.attribute import AttributeConverter
from material_convert.core.logger import LogLevel, Logger


class FakeUtils:
    def __init__(self):
        self.calls = []

    def collect_attribute_info(self, mat, attrs, logger=None):
        self.calls.append(("collect", mat, sorted(attrs)))
        return {a: {"value": None, "connection": None, "plug": f"{mat}.{a}"}
                for a in attrs}

    def node_name_from_plug(self, plug):
        return (plug or "").split(".")[0]

    def smart_connect(self, src, dst, logger=None):
        self.calls.append(("smart_connect", src, dst))
        return True

    def is_cc_node(self, node, config, logger=None):
        return False


class FakeCC:
    def transfer(self, *args, **kwargs):
        from material_convert.core.conversion.results import TransferOutcome

        return TransferOutcome()


def _conv(logger=None):
    return AttributeConverter(ConfigLoader(), FakeUtils(), FakeCC(),
                              logger or Logger())


def test_collect_attrs_includes_common_and_bump():
    loader = ConfigLoader()
    utils = FakeUtils()
    conv = AttributeConverter(loader, utils, FakeCC(), Logger())
    src = loader.get_material_config("aiStandardSurface")
    conv.collect_attrs("mat1", src)
    _, mat, attrs = utils.calls[0]
    assert mat == "mat1"
    assert "baseColor" in attrs
    assert "normalCamera" in attrs
    assert "specularRoughness" in attrs


def test_zero_black_colors():
    loader = ConfigLoader()
    conv = _conv()
    src = loader.get_material_config("aiStandardSurface")
    attr_info = {
        "baseColor": {"value": (0, 0, 0), "connection": None, "plug": "m.baseColor"},
        "base": {"value": 1.0, "connection": None, "plug": "m.base"},
        "specularColor": {"value": (0.5, 0.5, 0.5), "connection": None,
                          "plug": "m.specularColor"},
        "specular": {"value": 1.0, "connection": None, "plug": "m.specular"},
        "emissionColor": {"value": (0, 0, 0), "connection": "file1.outColor",
                          "plug": "m.emissionColor"},
        "emission": {"value": 1.0, "connection": None, "plug": "m.emission"},
    }
    conv._zero_black_colors(attr_info, src)
    assert attr_info["base"]["value"] == 0
    assert attr_info["specular"]["value"] == 1.0
    assert attr_info["emission"]["value"] == 1.0


def test_transfer_float_broadcast_to_color(monkeypatch):
    conv = _conv()
    calls = []
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr",
                        lambda plug, type=None: "float3")
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda plug, *v: calls.append((plug, v)))
    ok = conv._transfer_one("mat1", "baseColor", "srcColor",
                            {"value": 0.5, "connection": None}, {}, "arnold")
    assert ok is True
    assert calls == [("mat1.baseColor", (0.5, 0.5, 0.5))]


def test_transfer_float_to_float(monkeypatch):
    conv = _conv()
    calls = []
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr",
                        lambda plug, type=None: "float")
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda plug, *v: calls.append((plug, v)))
    ok = conv._transfer_one("mat1", "metallic", "srcVal",
                            {"value": 0.8, "connection": None}, {}, "arnold")
    assert ok is True
    assert calls == [("mat1.metallic", (0.8,))]


def test_transfer_color_falls_back_first_channel(monkeypatch):
    conv = _conv()
    calls = []
    state = {"n": 0}

    def set_attr(plug, *v):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("float3 -> float")
        calls.append((plug, v))

    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "setAttr", set_attr)
    ok = conv._transfer_one("mat1", "roughness", "srcColor",
                            {"value": (0.2, 0.3, 0.4), "connection": None},
                            {}, "arnold")
    assert ok is True
    assert calls == [("mat1.roughness", (0.2,))]


def test_transfer_color_all_fail(monkeypatch):
    log = Logger()
    conv = _conv(log)

    def set_attr(plug, *v):
        raise RuntimeError("boom")

    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "setAttr", set_attr)
    ok = conv._transfer_one("mat1", "roughness", "srcColor",
                            {"value": (0.2, 0.3, 0.4), "connection": None},
                            {}, "arnold")
    assert ok is False
    warns = [r for r in log.poll(0) if r.level == LogLevel.WARN]
    assert len(warns) == 1
    assert "failed to set color value" in warns[0].message


def test_transfer_unsupported_type(monkeypatch):
    log = Logger()
    conv = _conv(log)
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    ok = conv._transfer_one("mat1", "baseColor", "srcColor",
                            {"value": "hello", "connection": None}, {}, "arnold")
    assert ok is False
    warns = [r for r in log.poll(0) if r.level == LogLevel.WARN]
    assert len(warns) == 1
    assert "unsupported value type" in warns[0].message


def test_transfer_missing_target_plug(monkeypatch):
    log = Logger()
    conv = _conv(log)
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: False)
    ok = conv._transfer_one("mat1", "baseColor", "srcColor",
                            {"value": 0.5, "connection": None}, {}, "arnold")
    assert ok is False
    warns = [r for r in log.poll(0) if r.level == LogLevel.WARN]
    assert len(warns) == 1
    assert "does not exist" in warns[0].message


@pytest.mark.parametrize("color,expected", [
    ({"value": (1, 0, 0)}, 1),
    ({"value": (0, 0, 0)}, 0),
    ({"connection": {"node": "light", "plug": "light.outColor"}}, 1),
])
def test_folded_source_sets_explicit_target_weight(monkeypatch, color, expected):
    conv = _conv()
    source = conv.config.get_material_config("VRayMtl")
    target = conv.config.get_material_config("RedshiftMaterial")
    writes = {}
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda plug, *v: writes.update({plug: v}))
    result = conv.transfer_all("mat1", source, target, target.renderer,
                               {"illumColor": color}, {})
    assert result.ok and not result.issues
    assert writes["mat1.emission_weight"] == (expected,)


@pytest.mark.parametrize("source_mode,target_mode,expected_color,expected_weight", [
    ("split", "split", (1, 0.4, 0.2), (0.5,)),
    ("split", "folded", (0.5, 0.2, 0.1), None),
    ("folded", "split", (1, 0.4, 0.2), (1,)),
    ("folded", "folded", (1, 0.4, 0.2), None),
    ("folded", "weight_only", None, None),
    ("split", "unmapped", (1, 0.4, 0.2), None),
    ("unmapped", "split", (1, 0.4, 0.2), None),
])
def test_coat_weight_depends_on_config_not_renderer_or_empty_plug(
        monkeypatch, source_mode, target_mode, expected_color, expected_weight):
    def material(name, mode):
        return MaterialConfig({
            "material": {"node_type": name, "renderer": "fictional",
                         "fold_weight": ["coatColor"] if mode == "folded" else []},
            "coat": {"coatColor": "varnish" if mode != "weight_only" else "",
                     "coatWeight": "amount" if mode in ("split", "weight_only") else ""},
        }, name + ".json")

    conv = _conv()
    src = material("PaintA", source_mode)
    dst = material("PaintB", target_mode)
    writes = {}
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr", lambda *a, **kw: "float")
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda plug, *v: writes.update({plug: v}))
    data = {"varnish": {"value": (1, 0.4, 0.2)}}
    if source_mode == "split":
        data["amount"] = {"value": 0.5}
    report = conv.transfer_all("dest", src, dst, dst.renderer, data, {})
    assert report.ok
    omitted = {"weight_only": "coatColor", "unmapped": "coatWeight"}.get(target_mode)
    assert report.issues == (
        [f"{omitted}: no target mapping; source value omitted"] if omitted else [])
    assert writes.get("dest.varnish") == expected_color
    assert writes.get("dest.amount") == expected_weight


@pytest.mark.parametrize("fail", [False, True])
def test_derived_weight_respects_target_prerequisite(monkeypatch, fail):
    source = MaterialConfig({
        "material": {"fold_weight": ["coatColor"]},
        "coat": {"coatColor": "varnish"},
    }, "PaintA.json")
    target = MaterialConfig({
        "coat": {"coatColor": "varnish", "coatWeight": "amount",
                 "prerequisites": {"coatWeight": {"attribute": "enabled", "value": 1}}},
    }, "PaintB.json")
    writes = []

    def write(plug, *values):
        writes.append((plug, values))
        if fail and plug == "dest.enabled":
            raise RuntimeError("locked")

    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr", lambda *a, **kw: "float")
    monkeypatch.setattr(attribute_module.cmds, "setAttr", write)
    report = _conv().transfer_all("dest", source, target, "fictional",
                                  {"varnish": {"value": (1, 0, 0)}}, {})
    assert ("dest.enabled", (1,)) in writes
    if fail:
        assert report.critical and "coatWeight" in report.critical[0]
        assert all(plug != "dest.amount" for plug, _ in writes)
    else:
        assert report.ok and not report.issues
        assert writes.index(("dest.enabled", (1,))) < writes.index(("dest.amount", (1,)))


def test_transfer_scalar_invert(monkeypatch):
    conv = _conv()
    calls = []
    created = []
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr",
                        lambda plug, type=None: "float")
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda plug, *v: calls.append((plug, v)))
    monkeypatch.setattr(attribute_module.cmds, "shadingNode",
                        lambda kind, **kw: created.append(kind) or "reverse")
    ok = conv._transfer_one("mat1", "specularRoughness", "reflectionGlossiness",
                            {"value": 0.25, "connection": None}, {}, "arnold",
                            invert=True)
    assert ok is True
    assert calls == [("mat1.specularRoughness", (0.75,))]
    assert created == []


def test_transfer_scalar_invert_false_keeps_value(monkeypatch):
    conv = _conv()
    calls = []
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr",
                        lambda plug, type=None: "float")
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda plug, *v: calls.append((plug, v)))
    conv._transfer_one("mat1", "specularRoughness", "reflectionGlossiness",
                       {"value": 0.25, "connection": None}, {}, "arnold",
                       invert=False)
    assert calls == [("mat1.specularRoughness", (0.25,))]


@pytest.mark.parametrize("channel", ["specularRoughness", "coatRoughness", "fuzzRoughness"])
@pytest.mark.parametrize("fail", [False, True])
def test_connected_glossiness_inverts_at_target(monkeypatch, channel, fail):
    loader = ConfigLoader()
    utils = FakeUtils()
    log = Logger()
    conv = AttributeConverter(loader, utils, FakeCC(), log)
    source = loader.get_material_config("VRayMtl")
    target = loader.get_material_config("aiStandardSurface")

    created = []
    disconnected = []
    writes = []
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr",
                        lambda plug, type=None: "float")
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda plug, *v: writes.append((plug, v)))
    monkeypatch.setattr(attribute_module.cmds, "shadingNode",
                        lambda kind, **kw: created.append(kind) or "reverse")
    monkeypatch.setattr(attribute_module.cmds, "disconnectAttr",
                        lambda *a: disconnected.append(a))
    edges = []
    def connect(src, dst, **kwargs):
        if fail:
            raise RuntimeError("blocked")
        edges.append((src, dst, kwargs.get("force", False)))

    monkeypatch.setattr(attribute_module.cmds, "connectAttr", connect)
    monkeypatch.setattr(attribute_module.cmds, "connectionInfo",
                        lambda *a, **kw: "file1.outAlpha", raising=False)
    attr = source.get_maya_attr(channel)
    dest = "mat1." + target.get_maya_attr(channel)
    attr_info = {
        attr: {
            "value": None,
            "connection": {"node": "file1", "plug": "file1.outAlpha"},
            "plug": "src." + attr,
        },
    }
    report = conv.transfer_all(
        "mat1", source, target, "arnold", attr_info, {},
        invert_attrs={channel})

    assert report.ok
    assert created == ["reverse"]
    assert disconnected == []
    assert ("smart_connect", "file1.outAlpha", dest) in utils.calls
    assert any("inversion failed" in issue for issue in report.issues) == fail
    assert edges == ([] if fail else [
        ("file1.outAlpha", "reverse.inputX", False), ("reverse.outputX", dest, True)])


def test_trace_alpha_plug_follows_only_upstream(monkeypatch):
    """Regression: node-level listConnections must pass destination=False.

    Without it, Maya returned *.message / defaultRenderUtilityList plumbing and
    downstream plugs, so the alpha trace could jump into an unrelated material
    network and enable alphaIsLuminance on the wrong file.
    """
    conv = _conv()
    upstream_only = {
        "mat1.specularRoughness": ["rev.outputX"],
        "rev": ["realFile.outAlpha"],
    }
    # What a source=True-only query would return on node names (cross-talk).
    any_direction = {
        "mat1.specularRoughness": ["rev.outputX"],
        "rev": ["otherFile.outAlpha"],
    }

    def list_connections(node, plugs=False, source=False, destination=None):
        table = upstream_only if destination is False else any_direction
        return table.get(node, [])

    monkeypatch.setattr(attribute_module.cmds, "listConnections", list_connections)
    monkeypatch.setattr(attribute_module.cmds, "attributeQuery",
                        lambda attr, node=None, exists=True:
                        node in ("realFile", "otherFile"))
    assert conv._trace_alpha_plug("mat1.specularRoughness") == "realFile.outAlpha"


# --------------------------------------------------------------------------- #
# Alpha Is Luminance logging volume
# --------------------------------------------------------------------------- #

class _AlphaConfig:
    def __init__(self, attr_map):
        self.attr_map = attr_map


def test_missing_alpha_source_is_summarized_once(monkeypatch):
    """A material with ~30 mapped attributes must not log one line per attribute."""
    log = Logger()
    conv = _conv(log)
    target = ConfigLoader().get_material_config("aiStandardSurface")
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "listConnections", lambda *a, **k: [])

    failed, notes = conv._fix_alpha_luminance("mat1", "arnold", target)

    assert failed == []
    assert notes == []
    records = log.poll(0)
    assert not [r for r in records if "No alpha source traced" in r.message]
    summaries = [r for r in records if "no alpha source" in r.message]
    assert len(summaries) == 1
    assert summaries[0].level == LogLevel.DEBUG


def test_shared_target_attribute_is_traced_once(monkeypatch):
    """Two common attrs mapping to one target plug must not walk it twice."""
    log = Logger()
    conv = _conv(log)
    calls = []
    monkeypatch.setattr(conv, "_trace_alpha_plug",
                        lambda plug, *a, **k: calls.append(plug))
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)

    conv._fix_alpha_luminance(
        "mat1", "arnold",
        _AlphaConfig({"a": "shared", "b": "shared", "c": "other"}),
    )
    assert calls == ["mat1.shared", "mat1.other"]


def test_found_alpha_source_is_still_logged(monkeypatch):
    """Enabling alphaIsLuminance logs one INFO with the node and no issue."""
    log = Logger()
    conv = _conv(log)
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "listConnections",
                        lambda *a, **k: ["tex1.outAlpha"])
    monkeypatch.setattr(attribute_module.cmds, "attributeQuery", lambda *a, **k: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr", lambda *a, **k: False)
    set_calls = []
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda *a, **k: set_calls.append(a))

    failed, notes = conv._fix_alpha_luminance("mat1", "arnold", _AlphaConfig({"a": "shared"}))

    assert failed == []
    assert notes == []
    assert set_calls == [("tex1.alphaIsLuminance", True)]
    records = log.poll(0)
    messages = [r.message for r in records]
    assert any("Alpha source found" in m for m in messages)
    enabled = [r for r in records if "Enabled Alpha Is Luminance on tex1" in r.message]
    assert len(enabled) == 1
    assert enabled[0].level == LogLevel.INFO
    assert enabled[0].nodes == ("tex1",)
    assert not any("no alpha source" in m for m in messages)
    assert not any("Non-critical transfer issue" in m for m in messages)


def test_alpha_luminance_policy_follows_registry_configuration(
        monkeypatch, tmp_path):
    material_dir = tmp_path / "material"
    material_dir.mkdir()
    (material_dir / "common.json").write_text("{}", encoding="utf-8")
    cc_dir = tmp_path / "colorCorrection"
    cc_dir.mkdir()
    (cc_dir / "common.json").write_text(
        json.dumps({"parameters": {}}), encoding="utf-8")
    (tmp_path / "bumpNormal.json").write_text("{}", encoding="utf-8")
    (tmp_path / "renderers.json").write_text(json.dumps({
        "renderers": {
            "arnold": {"alpha_is_luminance": False},
            "redshift": {},
            "nova": {"alpha_is_luminance": False},
            "plain": {},
        },
    }), encoding="utf-8")
    monkeypatch.setattr(ConfigLoader, "_CONFIG_DIR", str(tmp_path))
    loader = ConfigLoader()
    conv = AttributeConverter(loader, FakeUtils(), FakeCC(), Logger())

    assert loader.alpha_luminance_enabled("arnold") is False
    assert loader.alpha_luminance_enabled("redshift") is True
    assert loader.alpha_luminance_enabled("nova") is False
    assert loader.alpha_luminance_enabled("plain") is True

    set_calls = []
    log = Logger()
    conv.log = log
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "listConnections",
                        lambda *a, **k: ["tex1.outAlpha"])
    monkeypatch.setattr(attribute_module.cmds, "attributeQuery",
                        lambda *a, **k: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr",
                        lambda *a, **k: False)
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda *a, **k: set_calls.append(a))

    for renderer in ("arnold", "nova"):
        conv._fix_alpha_luminance("mat1", renderer, _AlphaConfig({"a": "shared"}))
    assert set_calls == []
    skips = [r for r in log.poll(0) if "Alpha Is Luminance fix skipped" in r.message]
    assert len(skips) == 2
    assert all(r.level == LogLevel.DEBUG for r in skips)
    assert any("arnold" in r.message for r in skips)
    assert any("nova" in r.message for r in skips)

    for renderer in ("redshift", "plain"):
        conv._fix_alpha_luminance("mat1", renderer, _AlphaConfig({"a": "shared"}))
    assert set_calls == [
        ("tex1.alphaIsLuminance", True),
        ("tex1.alphaIsLuminance", True),
    ]


def test_already_enabled_alpha_luminance_is_debug_without_issue(monkeypatch):
    log = Logger()
    conv = _conv(log)
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(attribute_module.cmds, "listConnections",
                        lambda *a, **k: ["tex1.outAlpha"])
    monkeypatch.setattr(attribute_module.cmds, "attributeQuery", lambda *a, **k: True)
    monkeypatch.setattr(attribute_module.cmds, "getAttr", lambda *a, **k: True)
    set_calls = []
    monkeypatch.setattr(attribute_module.cmds, "setAttr",
                        lambda *a, **k: set_calls.append(a))

    failed, notes = conv._fix_alpha_luminance("mat1", "arnold", _AlphaConfig({"a": "shared"}))

    assert failed == []
    assert notes == []
    assert set_calls == []
    records = log.poll(0)
    already = [r for r in records if "already enabled" in r.message]
    assert len(already) == 1
    assert already[0].level == LogLevel.DEBUG
    assert not any("no alpha source" in r.message for r in records)
    assert already[0].nodes == ("tex1",)
    assert not any("Enabled Alpha Is Luminance on" in r.message for r in records)
    assert not any(r.level == LogLevel.WARN for r in records)


def test_transfer_all_defers_alpha_luminance_and_apply_preserves_issues(monkeypatch):
    loader = ConfigLoader()
    log = Logger()
    conv = AttributeConverter(loader, FakeUtils(), FakeCC(), log)
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("aiOpenPBRSurface")
    calls = []

    def fix(target_mat, target_renderer, target_config):
        calls.append((target_mat, target_renderer))
        return (["baseColor"], [])

    monkeypatch.setattr(conv, "_fix_alpha_luminance", fix)
    report = conv.transfer_all("mat1", source, target, "arnold", {}, {})
    assert calls == []
    assert report.ok is True

    issues = conv.apply_alpha_luminance("mat1", "arnold", target)
    assert calls == [("mat1", "arnold")]
    assert issues == ["baseColor: alphaIsLuminance not enabled"]


def test_apply_alpha_luminance_exception_is_a_warning_issue(monkeypatch):
    loader = ConfigLoader()
    log = Logger()
    conv = AttributeConverter(loader, FakeUtils(), FakeCC(), log)
    target = loader.get_material_config("aiOpenPBRSurface")

    def fail(*args):
        raise RuntimeError("alpha boom")

    monkeypatch.setattr(conv, "_fix_alpha_luminance", fail)
    issues = conv.apply_alpha_luminance("mat1", "arnold", target)

    assert issues == ["alphaIsLuminance fix failed: alpha boom"]
    warns = [r for r in log.poll(0) if r.level == LogLevel.WARN]
    assert any("alpha boom" in r.message for r in warns)


# Weighted source -> VRayMtl emission fold

@pytest.fixture
def vray_emission(monkeypatch):
    conv = _conv()
    source = conv.config.get_material_config("aiStandardSurface")
    target = conv.config.get_material_config("VRayMtl")
    cmds = attribute_module.cmds
    writes, outputs, deleted, created = {}, [], [], []
    monkeypatch.setattr(cmds, "objExists", lambda plug: True)
    monkeypatch.setattr(
        cmds, "shadingNode",
        lambda kind, **kw: created.append(kind)
        or ("mul" if kind == "multiplyDivide" else None))
    monkeypatch.setattr(cmds, "setAttr", lambda plug, *values: writes.update({plug: values}))
    monkeypatch.setattr(cmds, "delete", deleted.append)
    monkeypatch.setattr(cmds, "connectAttr", lambda src, dst, force: outputs.append((src, dst)))
    monkeypatch.setattr(cmds, "listConnections", lambda plug, **kw: [
        src for _, src, dst in conv.utils.calls if dst == plug])

    def transfer(color, weight, cc_cache=None):
        data = {"emissionColor": color}
        if weight is not None:
            data["emission"] = weight
        return conv.transfer_all("mat1", source, target, "vray", data, cc_cache or {})

    return transfer, conv, writes, outputs, deleted, created


def _connected(plug):
    return {"connection": {"node": plug.split(".")[0], "plug": plug}}


@pytest.mark.parametrize("weight", [0, 0.25, 1, 2.5])
def test_weighted_vray_static_emission(vray_emission, weight):
    transfer, _, writes, outputs, deleted, created = vray_emission
    rgb = (0.4, 0.6, 0.8)
    report = transfer({"value": rgb}, {"value": weight})
    assert report.ok and not report.issues
    assert writes == {"mat1.illumColor": tuple(x * weight for x in rgb)}
    assert not outputs and not deleted and not created


@pytest.mark.parametrize("weight", [0, 0.5, 1])
def test_weighted_vray_emission_texture(vray_emission, weight):
    transfer, conv, writes, outputs, deleted, created = vray_emission
    report = transfer(_connected("file1.outColor"), {"value": weight})
    assert report.ok and not created and not deleted and not outputs
    if weight == 0:
        assert not report.issues
        assert writes == {"mat1.illumColor": (0, 0, 0)}
        assert not conv.utils.calls
    elif weight == 1:
        assert not report.issues
        assert conv.utils.calls == [("smart_connect", "file1.outColor", "mat1.illumColor")]
        assert not writes
    else:
        assert conv.utils.calls == [("smart_connect", "file1.outColor", "mat1.illumColor")]
        assert not writes
        assert any("emissionWeight 0.5" in issue and "not folded" in issue
                   for issue in report.issues)


def test_dynamic_weight_keeps_converted_color_cc_and_reports_loss(vray_emission, monkeypatch):
    from material_convert.core.conversion.results import TransferOutcome
    transfer, conv, writes, outputs, deleted, created = vray_emission
    calls = []

    def convert_cc(entry, target, renderer):
        calls.append((entry, target, renderer))
        return TransferOutcome()

    monkeypatch.setattr(conv.cc_converter, "transfer", convert_cc)
    entry = {"cc_node": "cc1"}
    report = transfer(_connected("cc1.outColor"), _connected("remap.outValue"),
                      {"emissionColor": entry})
    assert report.ok and not writes and not outputs and not created and not deleted
    assert calls == [(entry, "mat1.illumColor", "vray")]
    assert not conv.utils.calls
    assert any("dynamic emissionWeight" in issue and "lost" in issue
               for issue in report.issues)


def test_cc_transfer_issues_reach_transfer_report(monkeypatch):
    from material_convert.core.conversion.results import TransferOutcome
    loader = ConfigLoader()
    cc_issue = "CC newCC.gamma: failed to set gamma to 2.5: locked"

    class IssueCC:
        def transfer(self, *args, **kwargs):
            return TransferOutcome(issues=[cc_issue])

    conv = AttributeConverter(loader, FakeUtils(), IssueCC(), Logger())
    source = loader.get_material_config("aiStandardSurface")
    target = loader.get_material_config("aiStandardSurface")
    monkeypatch.setattr(attribute_module.cmds, "objExists", lambda plug: True)
    attr_info = {
        "baseColor": {
            "value": None,
            "connection": {"node": "cc1", "plug": "cc1.outColor"},
            "plug": "mat1.baseColor",
        },
    }
    report = conv.transfer_all(
        "mat1", source, target, "arnold", attr_info,
        {"baseColor": {"cc_node": "cc1"}})

    assert report.ok
    assert report.critical == []
    assert report.issues == [cc_issue]


def test_dynamic_weight_cc_issue_keeps_connection_and_reports_issue(
        vray_emission, monkeypatch):
    from material_convert.core.conversion.results import TransferOutcome
    transfer, conv, writes, outputs, deleted, created = vray_emission
    cc_issue = "CC newCC.gamma: failed to set gamma to 2.5: locked"

    def convert_cc(entry, target, renderer):
        return TransferOutcome(issues=[cc_issue])

    monkeypatch.setattr(conv.cc_converter, "transfer", convert_cc)
    entry = {"cc_node": "cc1"}
    report = transfer(_connected("cc1.outColor"), _connected("remap.outValue"),
                      {"emissionColor": entry})

    assert report.ok
    assert report.issues[0] == cc_issue
    assert any("dynamic emissionWeight" in issue for issue in report.issues)
    assert not outputs and not writes and not deleted and not created
    assert not conv.utils.calls


@pytest.mark.parametrize("weight", [None, {"value": None}, {"value": float("nan")},
                                     {"value": float("inf")}, {"value": "bad"}])
def test_invalid_weight_warns_and_falls_back_to_black(vray_emission, weight):
    transfer, conv, writes, outputs, deleted, created = vray_emission
    report = transfer({"value": (1, 1, 1)}, weight)
    assert report.issues and not outputs and not created and not deleted
    assert writes == {"mat1.illumColor": (0, 0, 0)}
    assert any(r.level == LogLevel.WARN and "emissionWeight" in r.message
               for r in conv.log.poll(0))


def test_folded_weight_loss_never_creates_or_deletes_nodes(vray_emission):
    transfer, conv, writes, outputs, deleted, created = vray_emission
    report = transfer(_connected("file1.outColor"), {"value": 0.5})
    assert report.ok and report.issues
    assert not created and not deleted and not outputs
    assert conv.utils.calls == [("smart_connect", "file1.outColor", "mat1.illumColor")]
