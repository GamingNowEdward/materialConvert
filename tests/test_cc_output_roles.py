"""Pure Python tests for config-driven CC output role redirection."""

from material_convert.core.config.loader import ConfigLoader
from material_convert.core.conversion import cc as cc_module
from material_convert.core.conversion.cc import CCConverter
from material_convert.core.logger import LogLevel, Logger

LOADER = ConfigLoader()
_ARNOLD_CC = LOADER.get_cc_config_by_node_type("aiColorCorrect")


class ConfigView:
    """Expose a base CC config with test-specific output settings."""

    def __init__(self, base, **overrides):
        self._base = base
        self._overrides = overrides

    def __getattr__(self, name):
        if name in self._overrides:
            return self._overrides[name]
        return getattr(self._base, name)


class FakeConfigLoader:
    def __init__(self, source_configs=None, target_config=None):
        self.source_configs = dict(source_configs or {})
        self.target_config = target_config

    def get_cc_target_config(self, renderer):
        if renderer == "target":
            return self.target_config
        return None

    def get_cc_config_by_node_type(self, node_type):
        if node_type in self.source_configs:
            return self.source_configs[node_type]
        if (self.target_config is not None
                and node_type == self.target_config.node_type):
            return self.target_config
        return LOADER.get_cc_config_by_node_type(node_type)

    def get_cc_parameters(self):
        return LOADER.get_cc_parameters()

    def get_renderer_short_name(self, renderer):
        return LOADER.get_renderer_short_name(renderer)

    def __getattr__(self, name):
        return getattr(LOADER, name)


class GraphCmds:
    def __init__(self):
        self.node_types = {}
        self.upstream = {}
        self.downstream = {}
        self.history = {}
        self.connect_calls = []
        self.disconnect_calls = []
        self.connect_errors = {}

    def add_edge(self, src, dst):
        self._set_edge(src, dst)

    def _set_edge(self, src, dst):
        old_src = self.upstream.get(dst)
        if old_src is not None:
            old_dests = self.downstream.get(old_src)
            if old_dests and dst in old_dests:
                old_dests.remove(dst)
        self.upstream[dst] = src
        dests = self.downstream.setdefault(src, [])
        if dst not in dests:
            dests.append(dst)

    def nodeType(self, node):
        return self.node_types.get(node, "file")

    def listConnections(self, node_or_plug, source=True, destination=True,
                        plugs=False, connections=False):
        if connections and destination and not source:
            pairs = []
            for src, dests in self.downstream.items():
                if src.split(".", 1)[0] != node_or_plug:
                    continue
                for dst in dests:
                    pairs.extend((src, dst))
            return pairs
        if source and not destination:
            if "." in node_or_plug:
                src = self.upstream.get(node_or_plug)
                return [src] if src else []
            return [
                src for dst, src in self.upstream.items()
                if dst.split(".", 1)[0] == node_or_plug
            ]
        if destination and not source:
            if "." in node_or_plug:
                return list(self.downstream.get(node_or_plug, ()))
            return [
                dst for src, dests in self.downstream.items()
                if src.split(".", 1)[0] == node_or_plug
                for dst in dests
            ]
        if source and destination:
            node = node_or_plug
            result = [
                src for dst, src in self.upstream.items()
                if dst.split(".", 1)[0] == node
            ]
            result.extend(
                dst for src, dests in self.downstream.items()
                if src.split(".", 1)[0] == node
                for dst in dests
            )
            return result
        return []

    def listHistory(self, node, future=False, pdo=False, **kwargs):
        return list(self.history.get(node, ()))

    def connectAttr(self, src, dst, force=True):
        error = self.connect_errors.get(dst)
        if error is not None:
            raise error
        self.connect_calls.append((src, dst))
        self._set_edge(src, dst)

    def disconnectAttr(self, src, dst):
        self.disconnect_calls.append((src, dst))
        if self.upstream.get(dst) != src:
            raise RuntimeError(f"{src} -> {dst} is not connected")
        del self.upstream[dst]
        dests = self.downstream.get(src)
        if dests and dst in dests:
            dests.remove(dst)


class FakeUtils:
    def __init__(self, graph):
        self.graph = graph
        self.created = []
        self.smart_connects = []
        self.values = {}
        self._target_counter = 0

    def populate_neutral(self, node):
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
            self.values[(node, attr)] = value

    def create_cc_node(self, cc_config, base_name=None, logger=None):
        self.created.append(base_name)
        self._target_counter += 1
        return f"newCC{self._target_counter}"

    def smart_connect(self, src, dst, logger=None):
        self.smart_connects.append((src, dst))
        return True

    def cc_attribute_exists(self, node, attr):
        return (node, attr) in self.values

    def read_cc_raw_attr(self, node, attr):
        return self.values[(node, attr)]

    def is_cc_attr_driven(self, node, attr):
        return False

    def set_cc_raw_attr(self, node, attr, value):
        self.values[(node, attr)] = value

    def get_cc_input_plug(self, node, input_attr):
        return self.graph.upstream.get(f"{node}.{input_attr}")

    @staticmethod
    def node_name_from_plug(plug):
        return (plug or "").split(".", 1)[0]


def _make(monkeypatch, target_config, source_configs=None):
    graph = GraphCmds()
    monkeypatch.setattr(cc_module, "cmds", graph)
    utils = FakeUtils(graph)
    loader = FakeConfigLoader(source_configs, target_config)
    logger = Logger()
    converter = CCConverter(loader, utils, logger=logger)
    return converter, graph, utils, logger


def _source_config(*, output="srcColor", output_roles=None):
    roles = {} if output_roles is None else dict(output_roles)
    return ConfigView(
        _ARNOLD_CC,
        renderer="source",
        node_type="SourceCC",
        output=output,
        output_roles=roles,
    )


def _target_config(*, output="dstColor", output_roles=None):
    roles = {} if output_roles is None else dict(output_roles)
    return ConfigView(
        _ARNOLD_CC,
        renderer="target",
        node_type="TargetCC",
        output=output,
        output_roles=roles,
    )


def _attr_info(connection_node, plug):
    return {
        "baseColor": {
            "connection": {"node": connection_node, "plug": plug},
        },
    }


def test_main_output_name_redirects_direct_and_shared_edges(monkeypatch):
    source_cfg = _source_config(output="srcColor", output_roles={})
    target_cfg = _target_config(output="dstColor", output_roles={})
    converter, graph, utils, _logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types.update({"cc1": "SourceCC", "layered1": "layeredTexture"})
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.srcColor", "mat.baseColor")
    graph.add_edge("cc1.srcColor", "layered1.inputs[0].color")
    cache = converter.collect_chains(
        _attr_info("cc1", "cc1.srcColor"), target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    assert ("newCC1.dstColor", "newMat.baseColor") in utils.smart_connects
    assert ("file1.outColor", "newCC1.input") in utils.smart_connects
    assert ("newCC1.dstColor", "mat.baseColor") in graph.connect_calls
    assert ("newCC1.dstColor", "layered1.inputs[0].color") in graph.connect_calls
    assert graph.upstream["mat.baseColor"] == "newCC1.dstColor"
    assert graph.upstream["layered1.inputs[0].color"] == "newCC1.dstColor"
    assert "cc1.input" not in graph.upstream
    assert converter._converted["cc1"] == "newCC1"


def test_explicit_output_roles_redirect_serial_cc_component(monkeypatch):
    source_cfg = _source_config(
        output="srcColor",
        output_roles={
            "red": "srcRed",
            "green": "srcGreen",
            "blue": "srcBlue",
            "alpha": "srcAlpha",
        },
    )
    target_cfg = _target_config(
        output="dstColor",
        output_roles={
            "red": "dstRed",
            "green": "dstGreen",
            "blue": "dstBlue",
            "alpha": "dstAlpha",
        },
    )
    converter, graph, utils, _logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    for node in ("cc1", "cc2"):
        utils.populate_neutral(node)
        graph.node_types[node] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.srcRed", "cc2.input")
    graph.add_edge("cc2.srcColor", "mat.baseColor")
    cache = converter.collect_chains(
        _attr_info("cc2", "cc2.srcColor"), target_renderer="target")
    assert set(cache["baseColor"]["cc_entries"][i]["cc_node"]
               for i in range(2)) == {"cc1", "cc2"}

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    first_target = converter._converted["cc2"]
    upstream_target = converter._converted["cc1"]
    assert ("file1.outColor", f"{upstream_target}.input") in utils.smart_connects
    assert (f"{upstream_target}.dstRed", f"{first_target}.input") in utils.smart_connects
    assert (f"{first_target}.dstColor", "newMat.baseColor") in utils.smart_connects
    assert (f"{first_target}.dstColor", "mat.baseColor") in graph.connect_calls
    assert graph.upstream["mat.baseColor"] == f"{first_target}.dstColor"
    assert "cc1.input" not in graph.upstream
    assert "cc2.input" not in graph.upstream


def test_nested_component_plug_uses_configured_role(monkeypatch):
    source_cfg = _source_config(
        output="outColor",
        output_roles={"red": "outColorR"},
    )
    target_cfg = _target_config(
        output="outColor",
        output_roles={"red": "resultR"},
    )
    converter, graph, utils, _logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types["cc1"] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.outColor.outColorR", "mat.baseColor")
    cache = converter.collect_chains(
        _attr_info("cc1", "cc1.outColor.outColorR"),
        target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert outcome
    assert ("newCC1.resultR", "mat.baseColor") in graph.connect_calls
    assert ("newCC1.resultR", "newMat.baseColor") in utils.smart_connects


def test_multi_hop_component_redirects_through_intermediate(monkeypatch):
    source_cfg = _source_config(
        output="srcColor",
        output_roles={"red": "srcRed"},
    )
    target_cfg = _target_config(
        output="dstColor",
        output_roles={"red": "dstRed"},
    )
    converter, graph, utils, _logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types.update({"cc1": "SourceCC", "layered1": "layeredTexture"})
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.srcRed", "layered1.inputs[0].color")
    graph.add_edge("layered1.outColor", "mat.baseColor")
    cache = converter.collect_chains(
        _attr_info("layered1", "layered1.outColor"),
        target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    assert ("newCC1.dstRed", "layered1.inputs[0].color") in graph.connect_calls
    assert graph.upstream["layered1.inputs[0].color"] == "newCC1.dstRed"
    assert graph.upstream["mat.baseColor"] == "layered1.outColor"
    assert ("layered1.outColor", "newMat.baseColor") in utils.smart_connects
    assert "cc1.input" not in graph.upstream


def test_missing_alpha_on_shared_consumer_blocks_and_leaves_edges(
        monkeypatch):
    source_cfg = _source_config(
        output="srcColor",
        output_roles={
            "red": "srcRed",
            "green": "srcGreen",
            "blue": "srcBlue",
            "alpha": "srcAlpha",
        },
    )
    target_cfg = _target_config(
        output="dstColor",
        output_roles={
            "red": "dstRed",
            "green": "dstGreen",
            "blue": "dstBlue",
        },
    )
    converter, graph, utils, logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types["cc1"] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.srcColor", "mat.baseColor")
    graph.add_edge("cc1.srcAlpha", "otherMaterial.specularRoughness")
    cache = converter.collect_chains(
        _attr_info("cc1", "cc1.srcColor"), target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert not outcome
    assert any("output_role_missing" in item and "alpha" in item
               and "srcAlpha" in item and "TargetCC" in item
               for item in outcome.critical)
    assert any(record.level == LogLevel.ERROR
               and "output_role_missing" in record.message
               and "alpha" in record.message
               for record in logger.poll(0))
    assert utils.created == []
    assert utils.smart_connects == []
    assert graph.connect_calls == []
    assert "cc1.input" in graph.upstream
    assert graph.upstream["cc1.input"] == "file1.outColor"
    assert graph.upstream["mat.baseColor"] == "cc1.srcColor"
    assert graph.upstream["otherMaterial.specularRoughness"] == "cc1.srcAlpha"
    assert not converter._converted


def test_real_config_missing_alpha_target_is_critical(monkeypatch):
    graph = GraphCmds()
    monkeypatch.setattr(cc_module, "cmds", graph)
    utils = FakeUtils(graph)
    utils.populate_neutral("cc1")
    graph.node_types["cc1"] = "aiColorCorrect"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.outAlpha", "mat.baseColor")
    converter = CCConverter(LOADER, utils, logger=Logger())
    cache = converter.collect_chains(
        _attr_info("cc1", "cc1.outAlpha"), target_renderer="redshift")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "redshift")

    assert not outcome
    assert any("output_role_missing" in item and "alpha" in item
               and "RedshiftColorCorrection" in item
               and "redshift" in item for item in outcome.critical)
    assert utils.created == []
    assert utils.smart_connects == []
    assert graph.connect_calls == []
    assert graph.upstream["mat.baseColor"] == "cc1.outAlpha"
    assert graph.upstream["cc1.input"] == "file1.outColor"
    assert not converter._converted


def test_missing_component_role_is_critical(monkeypatch):
    source_cfg = _source_config(
        output="srcColor",
        output_roles={"green": "srcGreen"},
    )
    target_cfg = _target_config(
        output="dstColor",
        output_roles={"red": "dstRed"},
    )
    converter, graph, utils, _logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types["cc1"] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.srcGreen", "mat.baseColor")
    cache = converter.collect_chains(
        _attr_info("cc1", "cc1.srcGreen"), target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert not outcome
    assert any("output_role_missing" in item and "green" in item
               and "srcGreen" in item for item in outcome.critical)
    assert utils.created == []
    assert utils.smart_connects == []
    assert graph.connect_calls == []
    assert graph.upstream["mat.baseColor"] == "cc1.srcGreen"


def test_active_transaction_rolls_back_rewrites_after_alpha_failure(
        monkeypatch):
    source_cfg = _source_config(
        output="srcColor",
        output_roles={"alpha": "srcAlpha"},
    )
    target_cfg = _target_config(
        output="dstColor",
        output_roles={"red": "dstRed"},
    )
    converter, graph, utils, _logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types["cc1"] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.srcColor", "mat.baseColor")
    cache = {}
    converter._cache(cache, "baseColor", "cc1", source_cfg,
                     {"plug": "cc1.srcColor"})
    converter._cache(cache, "specularColor", "cc1", source_cfg,
                     {"plug": "cc1.srcAlpha"})

    converter.begin_transaction()
    first = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")
    assert first
    assert graph.upstream["mat.baseColor"] == "newCC1.dstColor"
    assert converter._converted["cc1"] == "newCC1"

    second = converter.transfer(
        cache["specularColor"], "newMat.specularColor", "target")

    assert not second
    assert any("output_role_missing" in item and "alpha" in item
               for item in second.critical)
    assert converter.has_transaction_changes()
    failures = converter.rollback_transaction()
    assert failures == []
    assert not converter._converted
    assert "newCC1" not in converter._generated_targets
    assert graph.upstream["mat.baseColor"] == "cc1.srcColor"
    assert graph.upstream["cc1.input"] == "file1.outColor"


def test_legacy_config_preserves_same_named_component_and_alpha(monkeypatch):
    source_cfg = _source_config(output="outColor", output_roles={})
    target_cfg = _target_config(output="outColor", output_roles={})
    converter, graph, utils, _logger = _make(
        monkeypatch, target_cfg, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types["cc1"] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.outColorR", "mat.baseColor")
    graph.add_edge("cc1.outAlpha", "otherMaterial.specularRoughness")
    cache = converter.collect_chains(
        _attr_info("cc1", "cc1.outColorR"), target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert outcome
    assert outcome.issues == [] and outcome.critical == []
    assert ("newCC1.outColorR", "mat.baseColor") in graph.connect_calls
    assert ("newCC1.outAlpha",
            "otherMaterial.specularRoughness") in graph.connect_calls
    assert ("newCC1.outColorR", "newMat.baseColor") in utils.smart_connects


def test_no_target_cc_bypass_reports_issue(monkeypatch):
    source_cfg = _source_config(output="outColor", output_roles={})
    converter, graph, utils, _logger = _make(
        monkeypatch, None, {"SourceCC": source_cfg})
    utils.populate_neutral("cc1")
    graph.node_types["cc1"] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.outColor", "mat.baseColor")
    cache = converter.collect_chains(
        _attr_info("cc1", "cc1.outColor"), target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert outcome
    assert len(outcome.issues) == 1
    assert "target_cc_missing" in outcome.issues[0]
    assert "bypass" in outcome.issues[0]
    assert "target" in outcome.issues[0]
    assert utils.smart_connects == [("file1.outColor", "newMat.baseColor")]
    assert utils.created == []


def test_no_target_cc_serial_chain_is_unsupported(monkeypatch):
    source_cfg = _source_config(output="outColor", output_roles={})
    converter, graph, utils, _logger = _make(
        monkeypatch, None, {"SourceCC": source_cfg})
    for node in ("cc1", "cc2"):
        utils.populate_neutral(node)
        graph.node_types[node] = "SourceCC"
    graph.add_edge("file1.outColor", "cc1.input")
    graph.add_edge("cc1.outColor", "cc2.input")
    graph.add_edge("cc2.outColor", "mat.baseColor")
    cache = converter.collect_chains(
        _attr_info("cc2", "cc2.outColor"), target_renderer="target")

    outcome = converter.transfer(
        cache["baseColor"], "newMat.baseColor", "target")

    assert outcome
    assert outcome.unsupported
    assert "serial" in outcome.unsupported[0]
    assert utils.smart_connects == []
    assert utils.created == []
    assert graph.connect_calls == []
