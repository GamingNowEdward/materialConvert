"""Regression tests for CC mode application, writes/readback, failures and dedup."""

from collections import defaultdict, deque
from dataclasses import replace
from types import SimpleNamespace

import pytest

from material_convert.core.config.loader import CCAccepts, ConfigLoader
from material_convert.core.conversion import cc as cc_module
from material_convert.core.conversion import cc_mapping
from material_convert.core.conversion.cc import CCConverter
from material_convert.core.conversion.results import TransferOutcome
from material_convert.core.logger import LogLevel, Logger

LOADER = ConfigLoader()
_ARNOLD_CC = LOADER.get_cc_config_by_node_type("aiColorCorrect")
_REDSHIFT_CC = LOADER.get_cc_config_by_node_type("RedshiftColorCorrection")


class FakeCmds:
    def __init__(self):
        self.node_types = {}
        self.upstream = {}

    def disconnectAttr(self, src, dst):
        self.upstream.pop(dst, None)

    def nodeType(self, node):
        return self.node_types.get(node, "aiColorCorrect")

    def listConnections(self, node_or_plug, **kwargs):
        return list(self.upstream.get(node_or_plug, []))


class FakeUtils:
    def __init__(self):
        self.created = []
        self.smart_connects = []
        self.values = {}
        self.driven = set()
        self.read_errors = {}
        self.read_fail_attrs = set()
        self.read_overrides = {}
        self.read_sequences = defaultdict(deque)
        self.read_error_sequences = defaultdict(deque)
        self.write_errors = {}
        self.write_error_sequences = defaultdict(deque)
        self.write_log = []
        self.read_log = []
        self.connect_fail = None
        self.create_error = None
        self.input_plug = "file1.outColor"
        self.input_error = None

    def set_value(self, node, attr, value):
        self.values[(node, attr)] = value

    def populate_redshift(self, node="cc1", **overrides):
        defaults = {
            "xsiMode": False, "updatedMode": True, "level": 2.0,
            "gamma": 1.0, "contrast": 0.5, "saturation": 1.0, "hue": 0.0,
        }
        defaults.update(overrides)
        for attr, value in defaults.items():
            self.set_value(node, attr, value)

    def populate_neutral_arnold(self, node="cc1"):
        for attr, value in {
            "multiply": (1.0, 1.0, 1.0), "exposure": 0.0,
            "add": (0.0, 0.0, 0.0), "gamma": 1.0,
            "contrastPivot": 0.18, "contrast": 1.0,
            "saturation": 1.0, "hueShift": 0.0,
        }.items():
            self.set_value(node, attr, value)

    def create_cc_node(self, cc_config, base_name=None, logger=None):
        if self.create_error is not None:
            raise self.create_error
        self.created.append(base_name)
        return "newCC"

    def smart_connect(self, src, dst, logger=None):
        if self.connect_fail is not None and self.connect_fail(src, dst):
            return False
        self.smart_connects.append((src, dst))
        return True

    def cc_attribute_exists(self, node, attr):
        return (node, attr) in self.values

    def read_cc_raw_attr(self, node, attr):
        self.read_log.append((node, attr))
        if self.read_error_sequences[(node, attr)]:
            error = self.read_error_sequences[(node, attr)].popleft()
            if error is not None:
                raise error
        if (node, attr) in self.read_errors:
            raise self.read_errors[(node, attr)]
        if node == "newCC" and attr in self.read_fail_attrs:
            raise RuntimeError(f"cannot read {attr}")
        if (node, attr) in self.read_sequences and self.read_sequences[(node, attr)]:
            return self.read_sequences[(node, attr)].popleft()
        if (node, attr) in self.read_overrides:
            return self.read_overrides[(node, attr)]
        return self.values[(node, attr)]

    def is_cc_attr_driven(self, node, attr):
        return (node, attr) in self.driven

    def set_cc_raw_attr(self, node, attr, value):
        self.write_log.append((node, attr, value))
        if self.write_error_sequences[(node, attr)]:
            error = self.write_error_sequences[(node, attr)].popleft()
            if error is not None:
                raise error
        if (node, attr) in self.write_errors:
            raise self.write_errors[(node, attr)]
        self.values[(node, attr)] = value

    def get_cc_input_plug(self, node, input_attr):
        if self.input_error is not None:
            raise self.input_error
        return self.input_plug

    @staticmethod
    def node_name_from_plug(plug):
        return (plug or "").split(".", 1)[0]


def _make(monkeypatch, utils=None):
    fake_cmds = FakeCmds()
    monkeypatch.setattr(cc_module, "cmds", fake_cmds)
    fake_utils = utils or FakeUtils()
    logger = Logger()
    converter = CCConverter(LOADER, fake_utils, logger=logger)
    return converter, fake_utils, logger


def _cache_redshift(converter, utils, **overrides):
    utils.populate_redshift(**overrides)
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    return cache["baseColor"]


def test_redshift_level_to_arnold_writes_reset_then_gain(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    param_writes = [
        (attr, value) for node, attr, value in utils.write_log
        if node == "newCC" and attr in ("exposure", "multiply")
    ]
    assert param_writes == [
        ("exposure", 0.0),
        ("multiply", (2.0, 2.0, 2.0)),
    ]
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    assert ("file1.outColor", "newCC.input") in utils.smart_connects


def test_redshift_level_to_vray_advanced_gain_writes_mode_order(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert outcome.issues == []
    writes = [
        (attr, value) for node, attr, value in utils.write_log
        if node == "newCC"
    ]
    assert writes == [
        ("lightness_mode", 1),
        ("adv_exposure_mode", 0),
        ("adv_brightness", 2.0),
    ]
    assert utils.values[("newCC", "lightness_mode")] == 1
    assert utils.values[("newCC", "adv_exposure_mode")] == 0


def test_redshift_level_to_redshift_sets_default_mode_switches(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "redshift")

    assert outcome
    writes = [
        (attr, value) for node, attr, value in utils.write_log
        if node == "newCC"
    ]
    assert writes == [
        ("xsiMode", False),
        ("updatedMode", False),
        ("level", 2.0),
    ]


def test_neutral_source_writes_no_params_and_logs_debug(monkeypatch):
    converter, utils, logger = _make(monkeypatch)
    entry = _cache_redshift(converter, utils, level=1.0)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome and outcome.issues == []
    param_attrs = {
        attr for node, attr, _value in utils.write_log
        if node == "newCC" and attr not in ("lightness_mode",
                                            "adv_exposure_mode")
    }
    assert param_attrs == set()
    debug_messages = [
        record.message for record in logger.poll(0)
        if record.level == LogLevel.DEBUG
    ]
    assert any("is neutral" in message and "omitted" in message
               for message in debug_messages)


def test_param_write_failure_is_warn_and_still_wires(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.write_errors[("newCC", "adv_brightness")] = RuntimeError("locked")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert len(outcome.issues) == 1
    message = outcome.issues[0]
    assert "write_failed" in message
    assert "adv_brightness" in message
    assert "raw=2.0" in message and "attempted=2.0" in message
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_param_readback_failure_is_warn_and_still_wires(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.read_fail_attrs.add("adv_brightness")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert outcome.issues
    assert "readback_failed" in outcome.issues[0]
    assert "adv_brightness" in outcome.issues[0]
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_param_readback_mismatch_is_warn_and_still_wires(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.read_overrides[("newCC", "adv_brightness")] = 1.5
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert "readback_mismatch" in outcome.issues[0]
    assert "expected 2.0" in outcome.issues[0]
    assert "read back 1.5" in outcome.issues[0]
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_param_readback_float32_tolerance_is_accepted(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.read_overrides[("newCC", "adv_brightness")] = 2.0000001
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert outcome.issues == []


def test_mode_switch_write_failure_is_critical_before_wiring(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.write_errors[("newCC", "lightness_mode")] = RuntimeError("locked")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("mode_switch_failed" in item and "locked" in item
               for item in outcome.critical)
    assert not utils.smart_connects
    assert not converter._converted
    attrs = [attr for node, attr, _value in utils.write_log
             if node == "newCC"]
    assert attrs == ["lightness_mode"]
    assert "adv_brightness" not in attrs


def test_mode_switch_readback_failure_is_critical(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.read_fail_attrs.add("adv_exposure_mode")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("mode_switch_failed" in item and "read back" in item
               for item in outcome.critical)
    assert not utils.smart_connects


def test_mode_verify_failure_is_critical(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    # The immediate switch read succeeds; the final whole-mode verification
    # reads an unexpected value.
    utils.read_sequences[("newCC", "adv_exposure_mode")].extend([0, 1])
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("mode_verify_failed" in item for item in outcome.critical)
    assert not utils.smart_connects


def test_node_creation_failure_is_critical_and_not_cached(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.create_error = RuntimeError("no node type")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("node_create_failed" in item and "no node type" in item
               for item in outcome.critical)
    assert utils.write_log == []
    assert utils.smart_connects == []
    assert not converter._converted


def test_input_connect_failure_is_critical_and_not_cached(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.connect_fail = lambda src, dst: dst.startswith("newCC.")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("input_connect_failed" in item for item in outcome.critical)
    assert not converter._converted


def test_disconnected_cc_input_constant_rgb_is_copied(monkeypatch):
    for raw, expected in (
        ([(0.0, 0.0, 0.0)], (0.0, 0.0, 0.0)),
        ([(0.2, 0.4, 0.6)], (0.2, 0.4, 0.6)),
    ):
        converter, utils, _logger = _make(monkeypatch)
        utils.input_plug = None
        utils.set_value("cc1", "input", raw)
        entry = _cache_redshift(converter, utils)

        outcome = converter.transfer(entry, "mat.baseColor", "vray")

        assert outcome
        assert outcome.issues == [] and outcome.critical == []
        assert ("newCC", "texture_map", expected) in utils.write_log
        assert utils.values[("newCC", "texture_map")] == expected
        assert ("file1.outColor", "newCC.texture_map") not in utils.smart_connects
        assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
        assert converter._converted["cc1"] == "newCC"


def test_constant_cc_input_nested_readback_is_verified(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.input_plug = None
    utils.set_value("cc1", "input", [(0.2, 0.4, 0.6)])
    utils.read_overrides[("newCC", "input")] = [(0.2, 0.4, 0.6)]
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert outcome
    assert ("newCC", "input", (0.2, 0.4, 0.6)) in utils.write_log
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_cc_input_query_failure_is_critical_and_not_cached(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.input_error = RuntimeError("query boom")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("input_query_failed" in item and "query boom" in item
               for item in outcome.critical)
    assert utils.created == []
    assert utils.smart_connects == []
    assert not converter._converted


def test_cc_input_read_failure_is_critical_and_not_cached(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.input_plug = None
    utils.read_errors[("cc1", "input")] = RuntimeError("read boom")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("input_read_failed" in item and "read boom" in item
               for item in outcome.critical)
    assert utils.created == []
    assert utils.smart_connects == []
    assert not converter._converted


def test_cc_target_node_name_uses_configured_renderer_short_name(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    monkeypatch.setattr(converter.config, "get_renderer_short_name",
                        lambda renderer: "zz")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert outcome
    assert utils.created == ["cc1_zz"]


def test_cc_constant_input_write_failure_is_critical_and_not_reused(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.populate_redshift()
    utils.input_plug = None
    utils.set_value("cc1", "input", [(0.2, 0.4, 0.6)])
    utils.write_errors[("newCC", "input")] = RuntimeError("write boom")
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    converter._cache(cache, "specularColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})

    first = converter.transfer(cache["baseColor"], "mat.baseColor", "arnold")
    second = converter.transfer(cache["specularColor"],
                                "mat.specularColor", "arnold")

    assert not first and not second
    assert any("input_write_failed" in item and "write boom" in item
               for item in first.critical)
    assert utils.created == ["cc1_ai", "cc1_ai"]
    assert utils.smart_connects == []
    assert not converter._converted


def test_cc_constant_input_readback_failure_is_critical(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.input_plug = None
    utils.set_value("cc1", "input", [(0.2, 0.4, 0.6)])
    utils.read_errors[("newCC", "input")] = RuntimeError("verify boom")
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert not outcome
    assert any("input_verify_failed" in item and "verify boom" in item
               for item in outcome.critical)
    assert utils.smart_connects == []
    assert not converter._converted


def test_cc_constant_input_readback_mismatch_is_critical(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.input_plug = None
    utils.set_value("cc1", "input", [(0.2, 0.4, 0.6)])
    utils.read_overrides[("newCC", "input")] = [(0.9, 0.9, 0.9)]
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert not outcome
    assert any("input_verify_failed" in item and "read back" in item
               and "expected" in item for item in outcome.critical)
    assert utils.smart_connects == []
    assert not converter._converted


def test_output_connect_failure_is_critical(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.connect_fail = lambda src, dst: dst == "mat.baseColor"
    entry = _cache_redshift(converter, utils)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("failed to connect CC newCC -> mat.baseColor" in item
               for item in outcome.critical)


def test_reused_cc_node_does_not_rewrite_parameters(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.populate_redshift()
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    converter._cache(cache, "specularColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})

    first = converter.transfer(cache["baseColor"], "mat.baseColor", "vray")
    write_count = len(utils.write_log)
    second = converter.transfer(cache["specularColor"],
                                "mat.specularColor", "vray")

    assert first.ok and second.ok
    assert utils.created == ["cc1_vray"]
    assert len(utils.write_log) == write_count
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    assert ("newCC.outColor", "mat.specularColor") in utils.smart_connects


def test_source_and_target_issues_are_deduped_and_reset(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.populate_redshift(saturation=0.7)
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    converter._cache(cache, "specularColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})

    first = converter.transfer(cache["baseColor"], "mat.baseColor", "vray")
    second = converter.transfer(cache["specularColor"],
                                "mat.specularColor", "vray")

    assert first.ok and second.ok
    assert len(first.issues) == 1
    assert "saturation" in first.issues[0]
    assert "unsupported_algorithm" in first.issues[0]
    assert second.issues == []
    # only the writable gain is written; saturation stays neutral
    written_attrs = [attr for node, attr, _value in utils.write_log
                     if node == "newCC"]
    assert written_attrs == [
        "lightness_mode", "adv_exposure_mode", "adv_brightness"]

    converter.reset()
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    next_material = converter.transfer(
        cache["baseColor"], "mat2.baseColor", "vray")
    assert next_material.ok and next_material.issues
    assert "unsupported_algorithm" in next_material.issues[0]


def test_driven_source_param_is_reported_and_not_written(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.populate_redshift()
    utils.driven.add(("cc1", "level"))
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    entry = cache["baseColor"]

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("driver cannot be preserved" in item and "level" in item
               for item in outcome.issues)
    assert all(attr != "adv_brightness"
               for node, attr, _value in utils.write_log
               if node == "newCC")
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_driven_source_mode_switch_reports_mode_unknown(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.populate_redshift()
    utils.driven.add(("cc1", "xsiMode"))
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    entry = cache["baseColor"]

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("switch_driven" in item and "xsiMode" in item
               for item in outcome.issues)
    assert all(attr != "adv_brightness"
               for node, attr, _value in utils.write_log
               if node == "newCC")
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_target_issue_dedup_shared_channel(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.populate_neutral_arnold()
    utils.set_value("cc1", "saturation", 0.7)
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})
    converter._cache(cache, "specularColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})

    first = converter.transfer(cache["baseColor"], "mat.baseColor", "vray")
    second = converter.transfer(cache["specularColor"],
                                "mat.specularColor", "vray")

    assert first.ok and second.ok
    assert len(first.issues) == 1
    assert "saturation" in first.issues[0]
    assert second.issues == []
    assert "adv_brightness" not in [
        attr for node, attr, _value in utils.write_log if node == "newCC"]


def test_multiple_target_issues_have_stable_keys(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.populate_neutral_arnold()
    utils.set_value("cc1", "saturation", 0.7)
    utils.set_value("cc1", "hueShift", 0.25)
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})

    outcome = converter.transfer(cache["baseColor"], "mat.baseColor",
                                 "redshift")

    assert outcome
    # Redshift target: saturation algorithm matches but is not writable; hue
    # matches but is not writable.
    assert len(outcome.issues) == 2
    joined = " | ".join(outcome.issues)
    assert "saturation" in joined and "hue" in joined
    assert "not_writable" in joined
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def test_redshift_updated_saturation_to_arnold_writes_exact_params(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(converter, utils, level=2.0, saturation=0.7)

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    writes = [(attr, value) for node, attr, value in utils.write_log
              if node == "newCC"]
    assert writes == [
        ("exposure", 0.0),
        ("multiply", (2.0, 2.0, 2.0)),
        ("saturation", 0.7),
    ]


def test_redshift_updated_gamma_to_vray_writes_derived_values_once(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(
        converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    writes = [(attr, value) for node, attr, value in utils.write_log
              if node == "newCC"]
    assert writes == [
        ("lightness_mode", 1),
        ("adv_exposure_mode", 0),
        ("adv_contrast", 1.5),
        ("adv_base", 1.0),
        ("adv_brightness", 1.25 ** 1.5),
    ]
    assert sum(1 for attr, _value in writes if attr == "adv_brightness") == 1


def test_redshift_updated_gamma_neutral_level_writes_brightness_one(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(
        converter, utils, level=1.0, gamma=2.0)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    writes = [(attr, value) for node, attr, value in utils.write_log
              if node == "newCC"]
    assert writes == [
        ("lightness_mode", 1),
        ("adv_exposure_mode", 0),
        ("adv_contrast", 2.0),
        ("adv_base", 1.0),
        ("adv_brightness", 1.0),
    ]


def test_redshift_updated_unsupported_values_are_warn_and_keep_wiring(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(
        converter, utils, level=2.0, gamma=1.5, saturation=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert outcome
    assert any("saturation" in issue and "out_of_scope" in issue
               for issue in outcome.issues)
    # Saturation was explicitly rejected on the source, so Arnold's Gamma
    # (which requires saturation 1.0) must not fall back to the neutral value.
    assert any("gamma" in issue and "unsupported_combination" in issue
               for issue in outcome.issues)
    writes = [(attr, value) for node, attr, value in utils.write_log
              if node == "newCC"]
    assert writes == [
        ("exposure", 0.0),
        ("multiply", (2.0, 2.0, 2.0)),
    ]
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects


def _set_safe_gamma_state(utils):
    assert utils.values[("newCC", "adv_contrast")] == 1.0
    assert utils.values[("newCC", "adv_base")] == 1.0
    assert utils.values[("newCC", "adv_brightness")] == pytest.approx(1.25)


def test_locked_constant_already_at_required_value_keeps_compensation(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.values[("newCC", "adv_base")] = 1.0
    utils.write_error_sequences[("newCC", "adv_base")].append(
        RuntimeError("locked"))
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("write_failed" in issue for issue in outcome.issues)
    assert utils.values[("newCC", "adv_contrast")] == 1.5
    assert utils.values[("newCC", "adv_brightness")] == 1.25 ** 1.5


def test_derived_parameter_write_failure_recovers_and_keeps_wiring(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.write_error_sequences[("newCC", "adv_base")].append(
        RuntimeError("locked"))
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("adv_base" in issue and "write_failed" in issue
               for issue in outcome.issues)
    assert outcome.critical == []
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    _set_safe_gamma_state(utils)
    writes = [
        (attr, value) for node, attr, value in utils.write_log
        if node == "newCC"
        and attr in ("adv_contrast", "adv_base", "adv_brightness")
    ]
    assert writes[0] == ("adv_contrast", 1.5)
    assert ("adv_contrast", 1.0) in writes
    assert ("adv_brightness", 1.25) in writes
    assert ("adv_brightness", 1.25 ** 1.5) not in writes


def test_derived_parameter_readback_mismatch_recovers_and_keeps_wiring(
        monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.read_sequences[("newCC", "adv_brightness")].append(1.0)
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("adv_brightness" in issue and "readback_mismatch" in issue
               for issue in outcome.issues)
    assert outcome.critical == []
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    _set_safe_gamma_state(utils)


def test_derived_primary_write_failure_recovers_safe_state(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.write_error_sequences[("newCC", "adv_contrast")].append(
        RuntimeError("locked driver"))
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("adv_contrast" in issue and "write_failed" in issue
               for issue in outcome.issues)
    assert outcome.critical == []
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    _set_safe_gamma_state(utils)
    writes = [
        (attr, value) for node, attr, value in utils.write_log
        if node == "newCC"
        and attr in ("adv_contrast", "adv_base", "adv_brightness")
    ]
    assert writes == [
        ("adv_contrast", 1.5),
        ("adv_contrast", 1.0),
        ("adv_base", 1.0),
        ("adv_brightness", 1.25),
    ]


def test_derived_primary_readback_failure_recovers_safe_state(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.read_error_sequences[("newCC", "adv_contrast")].append(
        RuntimeError("readback locked"))
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("adv_contrast" in issue and "readback_failed" in issue
               for issue in outcome.issues)
    assert outcome.critical == []
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    _set_safe_gamma_state(utils)


def test_derived_compensated_gain_write_failure_restores_plain_gain(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.write_error_sequences[("newCC", "adv_brightness")].append(
        RuntimeError("locked gain"))
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert outcome
    assert any("adv_brightness" in issue and "write_failed" in issue
               for issue in outcome.issues)
    assert outcome.critical == []
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    _set_safe_gamma_state(utils)
    writes = [
        (attr, value) for node, attr, value in utils.write_log
        if node == "newCC"
        and attr in ("adv_contrast", "adv_base", "adv_brightness")
    ]
    assert writes == [
        ("adv_contrast", 1.5),
        ("adv_base", 1.0),
        ("adv_brightness", 1.25 ** 1.5),
        ("adv_contrast", 1.0),
        ("adv_base", 1.0),
        ("adv_brightness", 1.25),
    ]


def test_derived_recovery_write_failure_is_critical_and_blocks_wiring(
        monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.write_error_sequences[("newCC", "adv_brightness")].append(
        RuntimeError("locked gain"))
    utils.write_error_sequences[("newCC", "adv_contrast")].extend(
        [None, RuntimeError("recovery locked driver")])
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("adv_brightness" in issue and "write_failed" in issue
               for issue in outcome.issues)
    assert any("recovery_failed" in item and "safe recovery" in item
               and "adv_contrast" in item and "recovery locked driver" in item
               for item in outcome.critical)
    assert utils.smart_connects == []
    assert not converter._converted


def test_derived_recovery_readback_failure_is_critical_and_blocks_wiring(
        monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    utils.write_error_sequences[("newCC", "adv_base")].append(
        RuntimeError("locked base"))
    utils.read_error_sequences[("newCC", "adv_brightness")].append(
        RuntimeError("recovery readback locked"))
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)

    outcome = converter.transfer(entry, "mat.baseColor", "vray")

    assert not outcome
    assert any("adv_base" in issue and "write_failed" in issue
               for issue in outcome.issues)
    assert any("recovery_failed" in item and "safe recovery" in item
               and "adv_brightness" in item
               and "recovery readback locked" in item
               for item in outcome.critical)
    assert utils.smart_connects == []
    assert not converter._converted


def test_derived_recovery_without_plain_mapping_is_critical(monkeypatch):
    converter, utils, _logger = _make(monkeypatch)
    entry = _cache_redshift(converter, utils, level=1.25, gamma=1.5)
    target_config = LOADER.get_cc_target_config("vray")
    source_analysis = entry["source_analysis"]
    plan = cc_mapping.plan_target_params(
        target_config, "cc1", source_analysis.parameters, "vray",
        unavailable_parameters=source_analysis.unavailable_parameters)
    mode_without_plain = SimpleNamespace(
        params=tuple(
            mapping for mapping in plan.mode.params
            if not (mapping.parameter == "gain"
                    and mapping.attribute == "adv_brightness")
        )
    )
    utils.write_error_sequences[("newCC", "adv_brightness")].append(
        RuntimeError("locked gain"))
    outcome = TransferOutcome()

    applied = converter._apply_target_parameters(
        "newCC", "cc1", plan.operations, "vray", outcome,
        mode=mode_without_plain,
        source_parameters=entry["source_analysis"].parameters,
    )

    assert applied is False
    assert not outcome.ok
    assert any("write_failed" in item for item in outcome.issues)
    assert any("recovery_failed" in item
               and "no plain representable 'gain'" in item
               for item in outcome.critical)


def _with_guard_values(config, parameter, values):
    accepts = CCAccepts(values=tuple(values))
    return replace(config, modes=tuple(
        replace(mode, params=tuple(
            replace(mapping, accepts=accepts)
            if mapping.parameter == parameter else mapping
            for mapping in mode.params
        ))
        for mode in config.modes
    ))


@pytest.mark.parametrize("parameter,values", [
    ("contrast", (1.0,)),
    ("contrast_pivot", (0.4,)),
])
def test_source_guard_failure_is_warn_issue_and_deduped(
        monkeypatch, parameter, values):
    converter, utils, logger = _make(monkeypatch)
    utils.populate_neutral_arnold()
    utils.set_value("cc1", "contrast", 1.5)
    utils.set_value("cc1", "contrastPivot", 0.5)
    source_config = _with_guard_values(_ARNOLD_CC, parameter, values)
    cache = {}
    converter._cache(cache, "baseColor", "cc1", source_config,
                     {"plug": "cc1.outColor"})
    converter._cache(cache, "specularColor", "cc1", source_config,
                     {"plug": "cc1.outColor"})

    first = converter.transfer(cache["baseColor"], "mat.baseColor", "vray")
    second = converter.transfer(cache["specularColor"],
                                "mat.specularColor", "vray")

    assert first.ok and second.ok
    assert first.critical == [] and second.critical == []
    assert len(first.issues) == 1
    assert f"parameter '{parameter}' reason=out_of_scope" in first.issues[0]
    assert any(record.level == LogLevel.WARN
               and f"parameter '{parameter}' reason=out_of_scope"
               in record.message
               for record in logger.poll(0))
    assert second.issues == []
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    assert ("newCC.outColor", "mat.specularColor") in utils.smart_connects
    assert not any(attr in ("contrast", "contrastPivot", "adv_contrast")
                   for _node, attr, _value in utils.write_log)


@pytest.mark.parametrize("case,source_reason", [
    ("neutral", None),
    ("not_writable", "not_writable"),
    ("read_failed", "read_failed"),
    ("driven", "driven"),
    ("missing", "missing_attribute"),
])
def test_converter_redshift_contrast_failure_blocks_arnold_gamma_end_to_end(
        monkeypatch, case, source_reason):
    converter, utils, logger = _make(monkeypatch)
    utils.populate_redshift(level=1.25, gamma=1.5)
    if case == "not_writable":
        utils.set_value("cc1", "contrast", 0.2)
    elif case == "read_failed":
        utils.read_errors[("cc1", "contrast")] = RuntimeError("contrast locked")
    elif case == "driven":
        utils.driven.add(("cc1", "contrast"))
    elif case == "missing":
        utils.values.pop(("cc1", "contrast"), None)
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _REDSHIFT_CC,
                     {"plug": "cc1.outColor"})
    entry = cache["baseColor"]
    analysis = entry["source_analysis"]

    assert analysis.parameters["gamma"].value == pytest.approx(1.5)
    assert analysis.parameters["gain"].value == pytest.approx((1.25,) * 3)
    if source_reason is None:
        assert "contrast" not in analysis.unavailable_parameters
    else:
        assert "contrast" in analysis.unavailable_parameters

    outcome = converter.transfer(entry, "mat.baseColor", "arnold")

    assert outcome
    assert outcome.critical == []
    writes = [(attr, value) for node, attr, value in utils.write_log
              if node == "newCC"]
    assert ("exposure", 0.0) in writes
    assert ("multiply", pytest.approx((1.25, 1.25, 1.25))) in [
        (attr, value) for attr, value in writes]
    if source_reason is None:
        assert ("gamma", 1.5) in writes
        assert outcome.issues == []
    else:
        assert all(attr != "gamma" for attr, _value in writes)
        assert len(outcome.issues) == 2
        assert any("parameter 'contrast'" in issue
                   and f"reason={source_reason}" in issue
                   for issue in outcome.issues)
        assert any("parameter 'gamma'" in issue
                   and "reason=unsupported_combination" in issue
                   for issue in outcome.issues)
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    assert ("file1.outColor", "newCC.input") in utils.smart_connects
    assert logger is not None


@pytest.mark.parametrize("parameter,values", [
    ("contrast", (1.0,)),
    ("contrast_pivot", (0.4,)),
])
def test_target_guard_failure_is_warn_issue_and_keeps_wiring(
        monkeypatch, parameter, values):
    converter, utils, logger = _make(monkeypatch)
    utils.populate_neutral_arnold()
    utils.set_value("cc1", "add", (0.2, 0.2, 0.2))
    utils.set_value("cc1", "contrast", 1.5)
    utils.set_value("cc1", "contrastPivot", 0.5)
    target_config = _with_guard_values(
        LOADER.get_cc_target_config("arnold"), parameter, values)

    class TargetOverride:
        def __getattr__(self, name):
            return getattr(LOADER, name)

        def get_cc_target_config(self, renderer):
            if renderer == "arnold":
                return target_config
            return LOADER.get_cc_target_config(renderer)

    converter.config = TargetOverride()
    cache = {}
    converter._cache(cache, "baseColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})
    converter._cache(cache, "specularColor", "cc1", _ARNOLD_CC,
                     {"plug": "cc1.outColor"})

    first = converter.transfer(cache["baseColor"], "mat.baseColor", "arnold")
    second = converter.transfer(cache["specularColor"],
                                "mat.specularColor", "arnold")

    assert first.ok and second.ok
    assert first.critical == [] and second.critical == []
    assert len(first.issues) == 1
    assert f"parameter '{parameter}' reason=out_of_scope" in first.issues[0]
    assert any(record.level == LogLevel.WARN
               and f"parameter '{parameter}' reason=out_of_scope"
               in record.message
               for record in logger.poll(0))
    assert second.issues == []
    writes = [
        (attr, value) for node, attr, value in utils.write_log
        if node == "newCC"
    ]
    assert ("add", (0.2, 0.2, 0.2)) in writes
    assert not any(attr in ("contrast", "contrastPivot") for attr, _ in writes)
    assert ("newCC.outColor", "mat.baseColor") in utils.smart_connects
    assert ("newCC.outColor", "mat.specularColor") in utils.smart_connects
    assert ("file1.outColor", "newCC.input") in utils.smart_connects
