"""In-place CC replacement and recovery tests."""

import types

from material_convert.core.config.loader import ConfigLoader
from material_convert.core.conversion import cc as cc_module
from material_convert.core.conversion.cc import CCConverter
from material_convert.core.conversion.cc_mapping import SourceAnalysis
from material_convert.core.logger import Logger

_LOADER = ConfigLoader()
_ARNOLD_CC = _LOADER.get_cc_config_by_node_type("aiColorCorrect")


class FakeUtils:
    def __init__(self):
        self.created = []
        self.smart_connects = []
        self.values = {}
        self.driven = set()
        self.read_errors = {}
        self.write_errors = {}
        self.existence_errors = {}
        self.driver_errors = {}
        self.input_plug = "file1.outColor"
        self.input_error = None
        self.create_error = None
        self.connect_error = None

    def set_value(self, node, attr, value):
        self.values[(node, attr)] = value

    def populate_neutral_arnold(self, node="cc1"):
        for attr, value in {
            "multiply": (1.0, 1.0, 1.0),
            "exposure": 0.0,
            "add": (0.0, 0.0, 0.0),
            "gamma": 1.0,
            "contrastPivot": 0.18,
            "contrast": 1.0,
            "saturation": 1.0,
            "hueShift": 0.0,
        }.items():
            self.set_value(node, attr, value)

    def create_cc_node(self, cc_config, base_name=None, logger=None):
        if self.create_error is not None:
            raise self.create_error
        self.created.append(base_name)
        return "newCC"

    def smart_connect(self, src, dst, logger=None):
        if self.connect_error is not None and self.connect_error(src, dst):
            return False
        self.smart_connects.append((src, dst))
        return True

    def cc_attribute_exists(self, node, attr):
        error = self.existence_errors.get((node, attr))
        if error is not None:
            raise error
        return (node, attr) in self.values

    def read_cc_raw_attr(self, node, attr):
        error = self.read_errors.get((node, attr))
        if error is not None:
            raise error
        return self.values[(node, attr)]

    def is_cc_attr_driven(self, node, attr):
        error = self.driver_errors.get((node, attr))
        if error is not None:
            raise error
        return (node, attr) in self.driven

    def set_cc_raw_attr(self, node, attr, value):
        error = self.write_errors.get((node, attr))
        if error is not None:
            raise error
        self.values[(node, attr)] = value

    def get_cc_input_plug(self, node, input_attr):
        if self.input_error is not None:
            raise self.input_error
        return self.input_plug

    @staticmethod
    def node_name_from_plug(plug):
        return (plug or "").split(".", 1)[0]


class FakeConfig:
    def __init__(self, cc_config=None, materials=()):
        self.cc_config = cc_config
        self.materials = set(materials)

    def get_cc_target_config(self, renderer):
        return self.cc_config

    def get_cc_config_by_node_type(self, node_type):
        return self.cc_config if node_type else None

    def get_material_config(self, node_type):
        return object() if node_type in self.materials else None


class FakeCmds:
    def __init__(self):
        self.upstream = {}
        self.downstream = {}
        self.history = {}
        self.node_types = {}
        self.connect_calls = []
        self.connect_errors = {}

    def listConnections(self, node_or_plug, source=True, destination=True,
                        plugs=False, connections=False):
        if connections and destination and not source:
            return [plug for src, dests in self.downstream.items()
                    if src.split(".")[0] == node_or_plug
                    for dest in dests for plug in (src, dest)]
        if source and destination:
            return (list(self.upstream.get(node_or_plug, []))
                    + list(self.downstream.get(node_or_plug, [])))
        if source:
            return list(self.upstream.get(node_or_plug, []))
        if destination:
            return list(self.downstream.get(node_or_plug, []))
        return []

    def listHistory(self, node, future=False, pdo=False, **kwargs):
        return list(self.history.get(node, []))

    def disconnectAttr(self, src, dst):
        self.upstream.pop(dst, None)

    def nodeType(self, node):
        return self.node_types.get(node, "layeredTexture")

    def connectAttr(self, src, dst, force=True):
        error = self.connect_errors.get(dst)
        if error is not None:
            raise error
        self.connect_calls.append((src, dst))


def _make(monkeypatch, cmds=None, utils=None, config=None, populate=True):
    fake_cmds = cmds or FakeCmds()
    monkeypatch.setattr(cc_module, "cmds", fake_cmds)
    fake_utils = utils or FakeUtils()
    if populate:
        fake_utils.populate_neutral_arnold()
    converter = CCConverter(config or _LOADER, fake_utils, logger=Logger())
    return converter, fake_cmds, fake_utils


def _entry(**overrides):
    entry = {
        "cc_node": "cc1",
        "cc_config": _ARNOLD_CC,
        "source_analysis": SourceAnalysis(mode=_ARNOLD_CC.modes[0]),
        "input_plug": "file1.outColor",
        "output_plug": "cc1.outColor",
    }
    entry.update(overrides)
    return entry


def test_direct_topology_connects_target_plug(monkeypatch):
    converter, fake, utils = _make(monkeypatch)

    outcome = converter.transfer(_entry(), "mat.baseColor", "arnold")

    assert outcome
    assert utils.created == ["cc1_ai"]
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_indirect_chain_reuses_last_output_and_exact_consumer_plug(monkeypatch):
    converter, fake, utils = _make(monkeypatch)
    fake.downstream["cc1.outColorR"] = ["multiply1.input1X"]
    outcome = converter.transfer(
        _entry(output_plug="multiply1.output"), "mat.baseColor", "arnold")
    assert outcome and not outcome.unsupported
    assert fake.connect_calls == [("newCC.outColorR", "multiply1.input1X")]
    assert ("multiply1.output", "mat.baseColor") in utils.smart_connects


def test_mixed_direct_and_indirect_reuses_one_replacement(monkeypatch):
    converter, fake, utils = _make(monkeypatch)
    fake.node_types.update({
        "cc1": "aiColorCorrect",
        "layered1": "layeredTexture",
        "layered2": "layeredTexture",
        "mat": "aiStandardSurface",
    })
    fake.downstream["cc1.outColor"] = [
        "mat.baseColor",
        "layered1.inputs[1].color",
    ]
    fake.history["layered2"] = ["layered2", "layered1", "cc1"]
    attr_info = {
        "baseColor": {
            "connection": {"node": "cc1", "plug": "cc1.outColor"},
        },
        "specularColor": {
            "connection": {"node": "layered2", "plug": "layered2.outColor"},
        },
    }

    cc_cache = converter.collect_chains(attr_info)
    direct = converter.transfer(
        cc_cache["baseColor"], "newMat.baseColor", "arnold")
    indirect = converter.transfer(
        cc_cache["specularColor"], "newMat.specularColor", "arnold")

    assert direct
    assert not direct.unsupported
    assert ("newCC.outColor", "newMat.baseColor") in utils.smart_connects
    assert indirect
    assert not indirect.unsupported
    assert utils.created == ["cc1_ai"]
    assert fake.connect_calls == [
        ("newCC.outColor", "mat.baseColor"),
        ("newCC.outColor", "layered1.inputs[1].color"),
    ]
    assert ("layered2.outColor", "newMat.specularColor") in utils.smart_connects


def test_partial_redirect_failure_restores_original(monkeypatch):
    converter, fake, utils = _make(monkeypatch)
    fake.downstream["cc1.outColor"] = ["first.color", "locked.color"]
    fake.connect_errors["locked.color"] = RuntimeError("locked")
    outcome = converter.transfer(_entry(), "target.baseColor", "arnold")
    assert not outcome and outcome.critical
    assert fake.connect_calls == [
        ("newCC.outColor", "first.color"), ("cc1.outColor", "first.color")]
    assert not converter._converted


def test_target_without_cc_config_connects_raw_input(monkeypatch):
    config = FakeConfig(None)
    converter, _fake, utils = _make(monkeypatch, config=config)

    outcome = converter.transfer(_entry(), "mat.baseColor", "arnold")

    assert outcome
    assert utils.smart_connects == [("file1.outColor", "mat.baseColor")]
    assert utils.created == []


def test_indirect_source_without_target_cc_config_never_connects_raw(monkeypatch):
    config = FakeConfig(None)
    converter, fake, utils = _make(monkeypatch, config=config)

    outcome = converter.transfer(
        _entry(output_plug="layered1.outColor"),
        "mat.baseColor", "arnold")

    assert outcome
    assert outcome.unsupported
    assert "layered1" in outcome.unsupported[0]
    assert utils.smart_connects == []
    assert utils.created == []
    assert fake.connect_calls == []


def test_cache_selects_mode_once_and_skips_unmatched_parameters(monkeypatch):
    from unittest.mock import Mock

    converter, _fake, utils = _make(monkeypatch)
    config = _LOADER.get_cc_config_by_node_type("VRayColorCorrection")
    select = Mock(wraps=cc_module.cc_mapping.select_source_mode)
    read = Mock(wraps=converter._read_parameter)
    monkeypatch.setattr(cc_module.cc_mapping, "select_source_mode", select)
    monkeypatch.setattr(converter, "_read_parameter", read)
    utils.set_value("cc1", "adv_exposure_mode", 0)
    for switch in (0, 99):
        select.reset_mock()
        read.reset_mock()
        utils.set_value("cc1", "lightness_mode", switch)
        cache = {}
        converter._cache(cache, "baseColor", "cc1", config, {"plug": "cc1.outColor"})
        select.assert_called_once()
        analysis = cache["baseColor"]["source_analysis"]
        if switch == 0:
            assert analysis.mode.id == "standard"
            assert [call.args[1] for call in read.call_args_list] == [
                mapping.attribute for mapping in analysis.mode.params]
        else:
            read.assert_not_called()
            assert analysis.issues[0].reason_code == "no_mode_match"


def test_cache_records_source_output_slot(monkeypatch):
    """The slot the material actually reads (e.g. outAlpha) is remembered."""
    converter, _fake, _utils = _make(monkeypatch)
    cache = {}

    converter._cache(cache, "specularRoughness", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outAlpha"})

    assert cache["specularRoughness"]["source_output_attr"] == "outAlpha"
    assert cache["specularRoughness"]["source_analysis"].mode is not None
    assert cache["specularRoughness"]["input_plug"] == "file1.outColor"


def test_cache_ignores_foreign_output_plug(monkeypatch):
    converter, _fake, _utils = _make(monkeypatch)
    cache = {}

    # the material is fed through an intermediate node, so the CC output slot is
    # unknown here
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "lay1.outColor"})

    assert cache["baseColor"]["source_output_attr"] is None


def test_cc_scalar_channel_prefers_source_output_slot(monkeypatch):
    """A CC driving a float channel connects through outAlpha, not outColor."""
    converter, fake, utils = _make(monkeypatch)
    cache = {}
    converter._cache(cache, "specularRoughness", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outAlpha"})

    outcome = converter.transfer(cache["specularRoughness"],
                                 "mat.specularRoughness", "arnold")

    assert outcome
    assert ("newCC.outAlpha", "mat.specularRoughness") in utils.smart_connects
    assert ("newCC.outColor", "mat.specularRoughness") not in utils.smart_connects


def test_cc_param_read_failure_is_reported_as_issue(monkeypatch):
    converter, _fake, utils = _make(monkeypatch)
    utils.read_errors[("cc1", "gamma")] = RuntimeError("boom")
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})

    outcome = converter.transfer(cache["baseColor"], "mat.baseColor", "arnold")

    assert outcome
    assert outcome.issues
    issue = outcome.issues[0]
    assert "cc1.gamma" in issue
    assert "gamma" in issue and "boom" in issue
    assert "raw=" in issue and "attempted=" in issue


def test_cc_mode_switch_failure_blocks_connection_and_cache(monkeypatch):
    converter, _fake, utils = _make(monkeypatch)
    utils.write_errors[("newCC", "lightness_mode")] = RuntimeError("locked mode")
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})

    result = converter.transfer(cache["baseColor"], "mat.baseColor", "vray")

    assert not result
    assert any("mode" in item and "locked mode" in item for item in result.critical)
    assert not utils.smart_connects
    assert not converter._converted


def test_cc_param_write_failure_is_non_critical_and_keeps_connection(monkeypatch):
    converter, _fake, utils = _make(monkeypatch)
    utils.set_value("cc1", "gamma", 2.0)
    utils.write_errors[("newCC", "gamma")] = RuntimeError("locked")
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})

    outcome = converter.transfer(cache["baseColor"], "mat.baseColor", "arnold")

    assert outcome
    assert outcome.issues
    assert "write_failed" in outcome.issues[0]
    assert "gamma" in outcome.issues[0] and "2.0" in outcome.issues[0]
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_source_issue_is_counted_once_and_reset_per_material(monkeypatch):
    converter, _fake, utils = _make(monkeypatch)
    utils.read_errors[("cc1", "gamma")] = RuntimeError("boom")
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})
    converter._cache(cache, "specularColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})

    first = converter.transfer(cache["baseColor"], "mat.baseColor", "arnold")
    second = converter.transfer(cache["specularColor"],
                                "mat.specularColor", "arnold")

    assert first.ok and second.ok
    assert utils.created == ["cc1_ai"]
    assert first.issues == [first.issues[0]]
    assert "cc1.gamma" in first.issues[0]
    assert second.issues == []
    assert ("newCC.outColor", "mat.specularColor") in utils.smart_connects

    converter.reset()
    utils.created.clear()
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})
    next_material = converter.transfer(
        cache["baseColor"], "mat2.baseColor", "arnold")
    assert next_material.ok
    assert next_material.issues
    assert "cc1.gamma" in next_material.issues[0]
    assert utils.created == ["cc1_ai"]
