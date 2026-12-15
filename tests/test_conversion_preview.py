"""Read-only conversion preview and pre-execution revalidation tests (no Maya)."""

import pytest

from material_convert.core import converter as converter_module
from material_convert.core.config_loader import ConfigLoader, MaterialConfig
from material_convert.core.conversion_preview import (
    ConversionPreviewer,
    STATUS_BLOCKED,
    STATUS_READY,
    STATUS_SKIPPED,
    STATUS_WARNING,
    revalidate_preview_material,
)
from material_convert.core.converter import MaterialConverter
from material_convert.core.logger import Logger, LogLevel
from material_convert.core.results import ConversionResult


class ForbiddenWrite(BaseException):
    """Raised when preview touches a scene-writing Maya command."""


class FakeScene:
    """Small read-only scene model with fail-loud write stubs."""

    def __init__(self):
        self.nodes = {}
        self.uuids = {}
        self.attrs = {}
        self.locks = {}
        self.edges = []
        self.history = {}
        self.plugins = {}
        self.scene_name = "scene.mb"
        self.fail_connections = set()
        self.fail_attrs = set()
        self.write_calls = []
        self.undo_calls = []
        self.allow_undo = False

    # ---- test setup helpers ------------------------------------------- #
    def add_node(self, name, node_type, uuid=None):
        self.nodes[name] = node_type
        self.uuids[name] = uuid or ("uuid-" + name)
        return name

    def add_edge(self, src, dst):
        self.edges.append((src, dst))

    def remove_edge(self, src, dst):
        self.edges.remove((src, dst))

    # ---- read-only Maya command surface ------------------------------- #
    def nodeType(self, node):
        if node not in self.nodes:
            raise RuntimeError(f"node '{node}' does not exist")
        return self.nodes[node]

    def objExists(self, item):
        if item in self.nodes:
            return True
        if "." in item:
            if item in self.attrs or item in self.locks:
                return True
            for src, dst in self.edges:
                if src == item or dst == item:
                    return True
        return False

    def getAttr(self, plug, **kwargs):
        if kwargs.get("lock"):
            return bool(self.locks.get(plug, False))
        if plug in self.fail_attrs:
            raise RuntimeError(f"attribute read failed: {plug}")
        if plug not in self.attrs:
            raise RuntimeError(f"attribute not found: {plug}")
        return self.attrs[plug]

    def listConnections(self, item, source=True, destination=True, plugs=False,
                        connections=False, type=None, **kwargs):
        del connections, kwargs
        if item in self.fail_connections:
            raise RuntimeError(f"connection read failed: {item}")
        results = []
        for src, dst in self.edges:
            src_node = src.split(".", 1)[0]
            dst_node = dst.split(".", 1)[0]
            if "." in item:
                src_match = src == item
                dst_match = dst == item
            else:
                src_match = src_node == item
                dst_match = dst_node == item
            candidates = []
            if source and destination:
                if dst_match:
                    candidates.append((src, src_node))
                if src_match:
                    candidates.append((dst, dst_node))
            elif source:
                if dst_match:
                    candidates.append((src, src_node))
            elif destination:
                if src_match:
                    candidates.append((dst, dst_node))
            for plug, node in candidates:
                if type is not None and self.nodes.get(node) != type:
                    continue
                value = plug if plugs else node
                if value not in results:
                    results.append(value)
        return results

    def listHistory(self, node, future=False, pdo=True):
        del future, pdo
        return [node] + list(self.history.get(node, []))

    def ls(self, *args, **kwargs):
        if kwargs.get("uuid"):
            if not args:
                return []
            node = args[0]
            return [self.uuids[node]] if node in self.nodes else []
        if "type" in kwargs:
            return [name for name, node_type in self.nodes.items()
                    if node_type == kwargs["type"]]
        if args:
            return [name for name in args if name in self.nodes]
        return list(self.nodes)

    def attributeQuery(self, attr, node=None, exists=True, **kwargs):
        del exists, kwargs
        if attr == "fileTextureName":
            return self.nodes.get(node) == "file"
        if attr == "alphaIsLuminance":
            return f"{node}.{attr}" in self.attrs
        return False

    def pluginInfo(self, plugin, query=True, loaded=True, path=False, **kwargs):
        del query, kwargs
        state = self.plugins.get(plugin, "loaded")
        if state == "loaded":
            if path:
                return f"C:/plugins/{plugin}.mll"
            return bool(loaded)
        if state == "not_loaded":
            if path:
                return f"C:/plugins/{plugin}.mll"
            return False if loaded else None
        if state == "unavailable":
            raise RuntimeError(f"Plug-in, '{plugin}', was not found on MAYPATH")
        if state == "undetermined":
            raise RuntimeError("plugin query failed unexpectedly")
        raise RuntimeError(f"unknown configured plugin state: {state}")

    def file(self, query=True, sceneName=True, **kwargs):
        del query, kwargs
        if sceneName:
            return self.scene_name
        return ""

    # ---- fail-loud write stubs ---------------------------------------- #
    def _forbidden(self, name, *args, **kwargs):
        del args, kwargs
        self.write_calls.append(name)
        raise ForbiddenWrite(f"preview must not call {name}")

    def setAttr(self, *args, **kwargs):
        self._forbidden("setAttr", *args, **kwargs)

    def connectAttr(self, *args, **kwargs):
        self._forbidden("connectAttr", *args, **kwargs)

    def disconnectAttr(self, *args, **kwargs):
        self._forbidden("disconnectAttr", *args, **kwargs)

    def createNode(self, *args, **kwargs):
        self._forbidden("createNode", *args, **kwargs)

    def shadingNode(self, *args, **kwargs):
        self._forbidden("shadingNode", *args, **kwargs)

    def duplicate(self, *args, **kwargs):
        self._forbidden("duplicate", *args, **kwargs)

    def deleteAttr(self, *args, **kwargs):
        self._forbidden("deleteAttr", *args, **kwargs)

    def addAttr(self, *args, **kwargs):
        self._forbidden("addAttr", *args, **kwargs)

    def loadPlugin(self, *args, **kwargs):
        self._forbidden("loadPlugin", *args, **kwargs)

    def select(self, *args, **kwargs):
        self._forbidden("select", *args, **kwargs)

    def undoInfo(self, **kwargs):
        if not self.allow_undo:
            self._forbidden("undoInfo", **kwargs)
        self.undo_calls.append(kwargs)


def _previewer(scene, logger=None):
    return ConversionPreviewer(config=ConfigLoader(), cmds_module=scene,
                               logger=logger or Logger())


def _ready_scene(material="wood", node_type="aiStandardSurface",
                 target="aiOpenPBRSurface"):
    del target
    scene = FakeScene()
    scene.add_node(material, node_type)
    scene.add_node("sg1", "shadingEngine")
    scene.add_edge(f"{material}.outColor", "sg1.surfaceShader")
    return scene


def _codes(item):
    return [reason.code for reason in item.reasons]


def _preview(scene, materials, target):
    return _previewer(scene).preview(materials, target)


# --------------------------------------------------------------------------- #
# Core preview statuses and read-only contract
# --------------------------------------------------------------------------- #

def test_arnold_preview_and_conversion_never_list_unloaded_types(monkeypatch):
    from material_convert.core.converters import bump

    scene = _ready_scene()
    original_ls = scene.ls
    queried_types = []

    def record_ls(*args, **kwargs):
        if "type" in kwargs:
            queried_types.append(kwargs["type"])
        return original_ls(*args, **kwargs)

    monkeypatch.setattr(scene, "ls", record_ls)
    monkeypatch.setattr(converter_module, "cmds", scene)
    monkeypatch.setattr(bump, "cmds", scene)
    monkeypatch.setattr(converter_module.node_utils, "cmds", scene)
    converter = MaterialConverter()
    report = converter.preview_conversion(["wood"], "aiOpenPBRSurface")
    assert report.get("wood").status == STATUS_READY
    assert converter.revalidate_preview(report, "wood").ok
    assert converter.bump_converter._find_bn_node("wood") is None
    assert not set(queried_types).intersection(converter.config.get_all_bn_types())


def test_normal_fallback_checks_only_connected_configured_outputs():
    scene = _ready_scene()
    scene.add_node("legacy", "RedshiftNormalMap")
    scene.add_node("unrelated", "RedshiftNormalMap")
    scene.add_edge("unrelated.outDisplacementVector", "other.normalCamera")
    scene.add_edge("legacy.message", "wood.customMessage")
    previewer = _previewer(scene)
    config = previewer.config.get_material_config("aiStandardSurface")
    assert previewer._find_bn_node("wood", config, []) is None
    scene.add_edge("legacy.outDisplacementVector", "wood.customNormal")
    assert previewer._find_bn_node("wood", config, []) == "legacy"


def test_ready_material_preview_is_read_only_and_reports_sg():
    scene = _ready_scene()
    report = _preview(scene, ["wood"], "aiOpenPBRSurface")
    item = report.get("wood")

    assert item.status == STATUS_READY
    assert item.uuid == "uuid-wood"
    assert item.sgs == ["sg1"]
    assert item.summary == "1 SG"
    assert item.issues == []
    assert item.unverified
    assert report.summary() == {
        "total": 1, "ready": 1, "warning": 0, "blocked": 0,
        "skipped": 0, "issues": 0,
    }
    assert scene.write_calls == []
    assert scene.undo_calls == []


def test_preview_logs_dry_run_lifecycle_and_linked_material_details():
    scene = _ready_scene("wood")
    scene.add_node("paint", "aiStandardSurface")
    scene.add_node("stone", "aiStandardSurface")
    scene.add_node("stoneSG", "shadingEngine")
    scene.add_edge("stone.outColor", "stoneSG.surfaceShader")
    scene.locks["stoneSG.surfaceShader"] = True
    scene.add_node("metal", "aiOpenPBRSurface")
    log = Logger()
    log.info("before preview", source="Other")

    report = _previewer(scene, logger=log).preview(
        ["wood", "paint", "stone", "metal"], "aiOpenPBRSurface")
    dry = [r for r in log.poll(0) if r.source == "DryRun"]

    assert len(dry) == 6
    assert dry[0].level == LogLevel.INFO
    assert "start" in dry[0].message.lower()
    assert dry[-1].level == LogLevel.INFO
    assert "summary" in dry[-1].message.lower()
    assert all(r.context.get("run_id") == report.run_id for r in dry)
    assert all(r.context.get("target") == "aiOpenPBRSurface" for r in dry)

    by_material = {
        r.context.get("material"): r
        for r in dry if r.context.get("material")
    }
    assert set(by_material) == {"wood", "paint", "stone", "metal"}
    assert by_material["wood"].level == LogLevel.INFO
    assert by_material["paint"].level == LogLevel.WARN
    assert by_material["stone"].level == LogLevel.ERROR
    assert by_material["metal"].level == LogLevel.SKIP

    warning = by_material["paint"]
    assert "no_shading_engine" in warning.message
    assert "paint" in warning.nodes
    assert warning.context["status"] == STATUS_WARNING
    blocked = by_material["stone"]
    assert "sg_wiring_locked" in blocked.message
    assert "stoneSG" in blocked.nodes
    assert "stone" in blocked.nodes
    assert blocked.context["status"] == STATUS_BLOCKED
    skipped = by_material["metal"]
    assert "already_target" in skipped.message
    assert "metal" in skipped.nodes
    assert skipped.context["status"] == STATUS_SKIPPED

    summary = dry[-1]
    assert summary.context["total"] == 4
    assert summary.context["ready"] == 1
    assert summary.context["warning"] == 1
    assert summary.context["blocked"] == 1
    assert summary.context["skipped"] == 1
    assert any(r.source == "Other" and r.message == "before preview"
               for r in log.poll(0))
    assert scene.write_calls == []

    second = _previewer(scene, logger=log).preview(["wood"], "aiOpenPBRSurface")
    assert second.run_id != report.run_id
    assert any(r.context.get("run_id") == second.run_id
               for r in log.poll(0) if r.source == "DryRun")


def test_dry_run_logs_respect_existing_logger_limit_and_history():
    scene = _ready_scene("wood")
    log = Logger(max_records=4)
    log.info("old", source="Other")

    report = _previewer(scene, logger=log).preview(
        ["wood"], "aiOpenPBRSurface")

    assert log.max_records == 4
    records = log.poll(0)
    assert len(records) == 4
    assert any(r.source == "Other" and r.message == "old" for r in records)
    assert any(r.source == "DryRun" and r.context.get("run_id") == report.run_id
               for r in records)

    log.info("new", source="Other")
    records = log.poll(0)
    assert len(records) == 4
    assert not any(r.message == "old" for r in records)
    assert any(r.message == "new" for r in records)


def test_two_sgs_are_both_snapshotted():
    scene = _ready_scene()
    scene.add_node("sg2", "shadingEngine")
    scene.add_edge("wood.outColor", "sg2.surfaceShader")
    report = _preview(scene, ["wood"], "aiOpenPBRSurface")
    item = report.get("wood")
    assert item.status == STATUS_READY
    assert item.sgs == ["sg1", "sg2"]
    assert item.summary == "2 SGs"
    assert [entry["name"] for entry in item.state["sgs"]] == ["sg1", "sg2"]


def test_locked_sg_wiring_is_blocked():
    scene = _ready_scene()
    scene.locks["sg1.surfaceShader"] = True
    report = _preview(scene, ["wood"], "aiOpenPBRSurface")
    item = report.get("wood")
    assert item.status == STATUS_BLOCKED
    assert "sg_wiring_locked" in _codes(item)


def test_unreadable_sg_snapshot_is_blocked():
    scene = _ready_scene()
    scene.fail_connections.add("sg1.displacementShader")
    report = _preview(scene, ["wood"], "aiOpenPBRSurface")
    item = report.get("wood")
    assert item.status == STATUS_BLOCKED
    assert "sg_snapshot_unreadable" in _codes(item)


def test_no_shading_engine_is_warning():
    scene = FakeScene()
    scene.add_node("wood", "aiStandardSurface")
    report = _preview(scene, ["wood"], "aiOpenPBRSurface")
    item = report.get("wood")
    assert item.status == STATUS_WARNING
    assert _codes(item) == ["no_shading_engine"]
    assert item.sgs == []


def test_same_type_material_is_skipped_before_other_checks():
    scene = _ready_scene()
    report = _preview(scene, ["wood"], "aiStandardSurface")
    item = report.get("wood")
    assert item.status == STATUS_SKIPPED
    assert _codes(item) == ["already_target"]
    assert item.issues == []


def test_missing_target_config_is_blocked():
    scene = _ready_scene()
    report = _preview(scene, ["wood"], "NoSuchShader")
    item = report.get("wood")
    assert item.status == STATUS_BLOCKED
    assert _codes(item) == ["missing_target_config"]


def test_missing_source_material_identity_is_blocked():
    scene = FakeScene()
    report = _preview(scene, ["ghost"], "aiOpenPBRSurface")
    item = report.get("ghost")
    assert item.status == STATUS_BLOCKED
    assert _codes(item) == ["source_type_failed"]


# --------------------------------------------------------------------------- #
# Plugin availability (query only, never load)
# --------------------------------------------------------------------------- #

def test_plugin_not_loaded_is_warning_without_loading():
    scene = _ready_scene()
    scene.plugins["vrayformaya"] = "not_loaded"
    report = _preview(scene, ["wood"], "VRayMtl")
    item = report.get("wood")
    assert item.status == STATUS_WARNING
    assert "target_plugin_not_loaded" in _codes(item)
    assert scene.write_calls == []


def test_plugin_confirmed_unavailable_is_blocked():
    scene = _ready_scene()
    scene.plugins["vrayformaya"] = "unavailable"
    report = _preview(scene, ["wood"], "VRayMtl")
    item = report.get("wood")
    assert item.status == STATUS_BLOCKED
    assert "target_plugin_unavailable" in _codes(item)
    assert scene.write_calls == []


def test_plugin_undetermined_is_warning():
    scene = _ready_scene()
    scene.plugins["vrayformaya"] = "undetermined"
    report = _preview(scene, ["wood"], "VRayMtl")
    item = report.get("wood")
    assert item.status == STATUS_WARNING
    assert "target_plugin_undetermined" in _codes(item)


# --------------------------------------------------------------------------- #
# Inversion, unmapped connected channels
# --------------------------------------------------------------------------- #

def test_inversion_switches_are_reported_as_warning():
    scene = FakeScene()
    scene.add_node("vmat", "VRayMtl")
    scene.add_node("sg1", "shadingEngine")
    scene.add_edge("vmat.outColor", "sg1.surfaceShader")
    scene.attrs["vmat.useRoughness"] = 0
    report = _preview(scene, ["vmat"], "aiStandardSurface")
    item = report.get("vmat")
    assert item.status == STATUS_WARNING
    assert "inversion_required" in _codes(item)
    finding = next(r for r in item.reasons if r.code == "inversion_required")
    assert "specularRoughness" in finding.message
    assert item.state["switches"]["vmat.useRoughness"] == 0


def test_unreadable_inversion_switch_warns_and_assumes_inverted():
    scene = FakeScene()
    scene.add_node("vmat", "VRayMtl")
    scene.add_node("sg1", "shadingEngine")
    scene.add_edge("vmat.outColor", "sg1.surfaceShader")
    scene.attrs["vmat.useRoughness"] = 0
    scene.fail_attrs.add("vmat.useRoughness")
    report = _preview(scene, ["vmat"], "aiStandardSurface")
    item = report.get("vmat")
    assert item.status == STATUS_WARNING
    assert "switch_unreadable" in _codes(item)
    assert "inversion_required" in _codes(item)
    assert item.state["switches"]["vmat.useRoughness"] == "unreadable"


def test_vray_emission_weight_is_folded_into_color_not_unmapped():
    scene = _ready_scene()
    scene.add_node("tex", "file")
    scene.add_edge("tex.outColorR", "wood.emission")
    item = _preview(scene, ["wood"], "VRayMtl").get("wood")
    assert item.status == STATUS_READY
    assert "emissionWeight" in item.channels


def test_vray_preview_checks_alpha_on_driven_weight_but_not_muted_color():
    scene = _ready_scene()
    scene.add_node("tex", "file")
    scene.attrs["tex.alphaIsLuminance"] = False
    scene.add_edge("tex.outAlpha", "wood.emission")
    item = _preview(scene, ["wood"], "VRayMtl").get("wood")
    assert "alpha_luminance_change" in _codes(item)
    assert "unmapped_connected_channel" not in _codes(item)

    scene.remove_edge("tex.outAlpha", "wood.emission")
    scene.add_edge("tex.outAlpha", "wood.emissionColor")
    scene.attrs["wood.emission"] = 0
    item = _preview(scene, ["wood"], "VRayMtl").get("wood")
    assert item.status == STATUS_READY
    assert item.state["alpha_targets"] == []


def test_inactive_vray_sss_has_one_log_note_and_becomes_a_risk_when_enabled():
    scene = _ready_scene()
    scene.add_node("stone", "aiStandardSurface")
    scene.add_node("sg2", "shadingEngine")
    scene.add_edge("stone.outColor", "sg2.surfaceShader")
    scene.attrs["wood.subsurface"] = scene.attrs["stone.subsurface"] = 0
    log = Logger()
    report = _previewer(scene, log).preview(["wood", "stone"], "VRayMtl")
    assert report.summary()["ready"] == 2
    notes = [r for r in log.poll(0) if "Limited SSS support" in r.message]
    assert len(notes) == 1 and notes[0].level == LogLevel.INFO
    assert notes[0].context["run_id"] == report.run_id
    assert all(k in notes[0].message for k in ("subsurfaceRadius", "subsurfaceScale"))
    scene.attrs["wood.subsurface"] = 0.5
    outcome = revalidate_preview_material(
        report, "wood", "VRayMtl", ConfigLoader(), scene, Logger())
    assert not outcome.ok and "new risk" in outcome.reason
    assert not scene.write_calls


def test_vray_source_with_driven_sss_warns_that_target_uses_defaults():
    scene = _ready_scene(node_type="VRayMtl")
    scene.attrs["wood.useRoughness"] = True
    scene.add_node("tex", "file")
    scene.add_edge("tex.outColorR", "wood.translucencyAmount")
    log = Logger()
    item = _previewer(scene, log).preview(["wood"], "aiOpenPBRSurface").get("wood")
    assert item.status == STATUS_WARNING
    assert "channel_limit" in _codes(item)
    assert any(r.level == LogLevel.WARN and "target defaults" in r.message
               and "wood" in r.nodes for r in log.poll(0))


def test_unmapped_connected_channel_warns_but_unconnected_does_not():
    scene = _ready_scene()
    report = _preview(scene, ["wood"], "VRayMtl")
    assert report.get("wood").status == STATUS_READY

    scene.add_node("tex", "file")
    scene.add_edge("tex.outColor", "wood.subsurfaceRadius")
    report = _preview(scene, ["wood"], "VRayMtl")
    item = report.get("wood")
    assert item.status == STATUS_WARNING
    finding = next(r for r in item.reasons
                   if r.code == "unmapped_connected_channel")
    assert finding.channel == "subsurfaceRadius"
    assert "tex.outColor" in finding.message


def test_preview_uses_only_declared_rules_on_other_materials():
    loader = ConfigLoader()
    rules = [
        {"channel": "coat", "attributes": ["coatRoughness", "coatIor"],
         "active_when": "coatWeight", "message": "Check varnish."},
        {"channel": "fuzz", "attributes": ["fuzzRoughness"],
         "active_when": "fuzzWeight", "message": "Check fabric."},
    ]
    for name, limited in (("FullPaint", False), ("FlatPaint", True)):
        loader._material_configs[name] = MaterialConfig({
            "material": {"renderer": "arnold", "node_type": name,
                         "uiPanel_display_name": name,
                         "limitations": rules if limited else [],
                         "fold_weight": ["baseColor"] if limited else []},
            "base": {"baseColor": "paint", "baseColorWeight": "" if limited else "opacity"},
            "coat": {"coatWeight": "amount", "coatRoughness": "" if limited else "width",
                     "coatIor": ""},
            "fuzz": {"fuzzWeight": "fabric", "fuzzRoughness": "" if limited else "size"},
        }, name + ".json")
    scene = _ready_scene(node_type="FullPaint")
    scene.attrs.update({"wood.amount": 1.0, "wood.fabric": 0.0})
    scene.add_node("tex", "file")
    scene.add_edge("tex.outColorR", "wood.opacity")
    log = Logger()
    item = ConversionPreviewer(loader, scene, log).preview(["wood"], "FlatPaint").get("wood")
    assert _codes(item) == ["channel_limit"]
    assert "Check varnish." in item.summary and "coatRoughness" in item.summary
    assert "coatIor" not in item.summary  # missing on both sides
    assert any(r.level == LogLevel.INFO and "Check fabric." in r.message
               for r in log.poll(0))
    assert not scene.write_calls


# --------------------------------------------------------------------------- #
# Alpha sharing and incomplete downstream evidence
# --------------------------------------------------------------------------- #

def _alpha_scene(shared=True):
    scene = FakeScene()
    scene.add_node("matA", "aiStandardSurface")
    scene.add_node("matB", "aiStandardSurface")
    scene.add_node("file12", "file")
    scene.attrs["file12.alphaIsLuminance"] = False
    scene.add_edge("file12.outAlpha", "matA.diffuseRoughness")
    if shared:
        scene.add_edge("file12.outAlpha", "matB.diffuseRoughness")
    scene.add_node("sgA", "shadingEngine")
    scene.add_edge("matA.outColor", "sgA.surfaceShader")
    return scene


def test_alpha_luminance_change_on_shared_file_warns():
    scene = _alpha_scene(shared=True)
    report = _preview(scene, ["matA"], "aiOpenPBRSurface")
    item = report.get("matA")
    assert item.status == STATUS_WARNING
    codes = _codes(item)
    assert "alpha_luminance_change" in codes
    assert "alpha_luminance_shared" in codes
    shared = next(r for r in item.reasons
                  if r.code == "alpha_luminance_shared")
    assert "matA" in shared.message and "matB" in shared.message
    assert item.state["alpha_targets"][0]["file"] == "file12"
    assert scene.write_calls == []


def test_single_alpha_user_warns_without_shared_claim():
    scene = _alpha_scene(shared=False)
    report = _preview(scene, ["matA"], "aiOpenPBRSurface")
    item = report.get("matA")
    assert item.status == STATUS_WARNING
    codes = _codes(item)
    assert "alpha_luminance_change" in codes
    assert "alpha_luminance_shared" not in codes


def test_incomplete_shared_evidence_is_explicit():
    scene = _alpha_scene(shared=True)
    scene.fail_connections.add("file12")
    report = _preview(scene, ["matA"], "aiOpenPBRSurface")
    item = report.get("matA")
    assert item.status == STATUS_WARNING
    codes = _codes(item)
    assert "alpha_luminance_change" in codes
    assert "shared_evidence_incomplete" in codes
    assert item.state["shared_topology"]["file12"]["incomplete"] is True


# --------------------------------------------------------------------------- #
# Color correction topology
# --------------------------------------------------------------------------- #

def test_unsupported_multihop_cc_topology_is_warning():
    scene = _ready_scene()
    scene.add_node("layered1", "layeredTexture")
    scene.add_node("cc1", "aiColorCorrect")
    scene.add_node("other1", "file")
    scene.history["layered1"] = ["cc1"]
    scene.add_edge("layered1.outColor", "wood.baseColor")
    scene.add_edge("cc1.outColor", "layered1.inputs[1].color")
    scene.add_edge("other1.outColor", "layered1.inputs[1].color")
    # Same-renderer conversions reuse the CC chain unchanged.
    assert _preview(scene, ["wood"], "aiOpenPBRSurface").get("wood").status == STATUS_READY
    report = _preview(scene, ["wood"], "VRayMtl")
    item = report.get("wood")
    assert item.status == STATUS_WARNING
    finding = next(r for r in item.reasons
                   if r.code == "cc_unsupported_topology")
    assert "multi-hop CC chain through layered1" in finding.message
    assert item.state["cc_topology"][0]["topology"] == "unsupported"


def test_single_hop_cc_topology_is_supported():
    scene = _ready_scene()
    scene.add_node("layered1", "layeredTexture")
    scene.add_node("cc1", "aiColorCorrect")
    scene.history["layered1"] = ["cc1"]
    scene.add_edge("layered1.outColor", "wood.baseColor")
    scene.add_edge("cc1.outColor", "layered1.inputs[1].color")
    report = _preview(scene, ["wood"], "aiOpenPBRSurface")
    item = report.get("wood")
    assert item.status == STATUS_READY
    assert item.state["cc_topology"][0]["topology"] == "single_hop"


# --------------------------------------------------------------------------- #
# Normal space and legacy normal materialization
# --------------------------------------------------------------------------- #

def _normal_scene():
    scene = FakeScene()
    scene.add_node("rsMat", "RedshiftMaterial")
    scene.add_node("bn1", "RedshiftBumpMap")
    scene.add_node("nfile", "file")
    scene.add_node("sgR", "shadingEngine")
    scene.add_edge("rsMat.outColor", "sgR.surfaceShader")
    scene.add_edge("bn1.out", "rsMat.bump_input")
    scene.add_edge("nfile.outColor", "bn1.input")
    scene.attrs["bn1.inputType"] = 2
    scene.attrs["bn1.scale"] = 1.0
    return scene


def test_object_space_normal_on_arnold_is_flagged():
    scene = _normal_scene()
    report = _preview(scene, ["rsMat"], "aiStandardSurface")
    item = report.get("rsMat")
    assert item.status == STATUS_WARNING
    finding = next(r for r in item.reasons
                   if r.code == "normal_space_unsupported")
    assert "object-space normal not representable" in finding.message
    assert item.state["normal"]["space"] == "object"


def test_object_space_normal_on_vray_is_supported():
    scene = _normal_scene()
    report = _preview(scene, ["rsMat"], "VRayMtl")
    item = report.get("rsMat")
    assert item.status == STATUS_READY
    assert item.state["normal"]["space"] == "object"


def test_legacy_normal_node_warns_without_creating_nodes():
    scene = FakeScene()
    scene.add_node("rsMat", "RedshiftMaterial")
    scene.add_node("legacy1", "RedshiftNormalMap")
    scene.add_node("sgR", "shadingEngine")
    scene.add_edge("rsMat.outColor", "sgR.surfaceShader")
    scene.add_edge("legacy1.outDisplacementVector", "rsMat.bump_input")
    scene.attrs["legacy1.tex0"] = "C:/textures/legacy.png"
    before = dict(scene.nodes)
    report = _preview(scene, ["rsMat"], "aiStandardSurface")
    item = report.get("rsMat")
    assert item.status == STATUS_WARNING
    assert "legacy_normal_materialization" in _codes(item)
    assert scene.nodes == before
    assert scene.write_calls == []


def _arnold_normal_scene(strength=0.37):
    scene = FakeScene()
    scene.add_node("wood", "aiStandardSurface")
    scene.add_node("nrm1", "aiNormalMap")
    scene.add_node("nfile", "file")
    scene.add_node("sg1", "shadingEngine")
    scene.add_edge("wood.outColor", "sg1.surfaceShader")
    scene.add_edge("nrm1.outValue", "wood.normalCamera")
    scene.add_edge("nfile.outColor", "nrm1.input")
    scene.attrs["nrm1.strength"] = strength
    return scene


def _arnold_bump2d_scene(bump_height=0.42):
    scene = FakeScene()
    scene.add_node("wood", "aiStandardSurface")
    scene.add_node("bn1", "aiBump2d")
    scene.add_node("nfile", "file")
    scene.add_node("sg1", "shadingEngine")
    scene.add_edge("wood.outColor", "sg1.surfaceShader")
    scene.add_edge("bn1.outValue", "wood.normalCamera")
    scene.add_edge("nfile.outAlpha", "bn1.bumpMap")
    scene.attrs["bn1.bumpHeight"] = bump_height
    return scene


def _record_get_attr(scene):
    queries = []
    original = scene.getAttr

    def read(plug, **kwargs):
        queries.append(plug)
        return original(plug, **kwargs)

    scene.getAttr = read
    return queries


def test_arnold_normal_map_preview_uses_strength_and_revalidates():
    scene = _arnold_normal_scene(0.37)
    queries = _record_get_attr(scene)
    log = Logger()
    report = _previewer(scene, logger=log).preview(
        ["wood"], "RedshiftOpenPBRMaterial")
    item = report.get("wood")

    assert item.status == STATUS_READY
    assert item.state["normal"]["scale"] == pytest.approx(0.37)
    assert "nrm1.strength" in queries
    assert "nrm1.bumpHeight" not in queries
    debug_noise = [
        r for r in log.poll(0)
        if r.level == LogLevel.DEBUG
        and ("bumpHeight" in r.message or "Could not read scale" in r.message)
    ]
    assert debug_noise == []
    assert scene.write_calls == []

    outcome = revalidate_preview_material(
        report, "wood", "RedshiftOpenPBRMaterial",
        ConfigLoader(), scene, Logger())
    assert outcome.ok

    scene.attrs["nrm1.strength"] = 0.62
    outcome = revalidate_preview_material(
        report, "wood", "RedshiftOpenPBRMaterial",
        ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "normal" in outcome.reason.lower()

    scene.attrs["nrm1.strength"] = 0.0
    outcome = revalidate_preview_material(
        report, "wood", "RedshiftOpenPBRMaterial",
        ConfigLoader(), scene, Logger())
    assert not outcome.ok


def test_arnold_normal_zero_strength_is_captured_and_revalidates():
    scene = _arnold_normal_scene(0.0)
    report = _preview(scene, ["wood"], "RedshiftOpenPBRMaterial")
    item = report.get("wood")

    assert item.status == STATUS_READY
    assert item.state["normal"]["scale"] == pytest.approx(0.0)
    outcome = revalidate_preview_material(
        report, "wood", "RedshiftOpenPBRMaterial",
        ConfigLoader(), scene, Logger())
    assert outcome.ok

    scene.attrs["nrm1.strength"] = 0.62
    outcome = revalidate_preview_material(
        report, "wood", "RedshiftOpenPBRMaterial",
        ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "normal" in outcome.reason.lower()


def test_arnold_bump2d_preview_uses_bump_height():
    scene = _arnold_bump2d_scene(0.42)
    queries = _record_get_attr(scene)
    report = _preview(scene, ["wood"], "RedshiftOpenPBRMaterial")
    item = report.get("wood")

    assert item.status == STATUS_READY
    assert item.state["normal"]["scale"] == pytest.approx(0.42)
    assert "bn1.bumpHeight" in queries
    assert "bn1.strength" not in queries


def test_unreadable_arnold_normal_strength_warns_in_dry_run():
    scene = _arnold_normal_scene(0.37)
    scene.fail_attrs.add("nrm1.strength")
    log = Logger()
    report = _previewer(scene, logger=log).preview(
        ["wood"], "RedshiftOpenPBRMaterial")
    item = report.get("wood")

    assert item.status == STATUS_WARNING
    findings = [r for r in item.reasons
                if r.severity == "warning" and "nrm1.strength" in r.message]
    assert findings
    assert "nrm1" in findings[0].nodes

    dry_warnings = [
        r for r in log.poll(0)
        if r.source == "DryRun" and r.level == LogLevel.WARN
        and r.context.get("material") == "wood"
    ]
    warning = next(r for r in dry_warnings if "nrm1.strength" in r.message)
    assert "nrm1" in warning.nodes
    assert "wood" in warning.nodes
    assert scene.write_calls == []


def test_strength_becoming_unreadable_stops_revalidation():
    scene = _arnold_normal_scene()
    report = _preview(scene, ["wood"], "RedshiftOpenPBRMaterial")
    scene.fail_attrs.add("nrm1.strength")
    result = revalidate_preview_material(report, "wood", cmds_module=scene)
    assert not result.ok
    assert "nrm1.strength" in result.reason
    assert scene.write_calls == []


def test_material_level_strength_is_only_read_for_an_active_input():
    scene = _ready_scene("wood", "VRayMtl")
    scene.attrs.update({"wood.useRoughness": 1, "wood.bumpMapType": 1,
                        "wood.bumpMult": 0.37})
    queries = _record_get_attr(scene)
    _preview(scene, ["wood"], "aiStandardSurface")
    assert "wood.bumpMult" not in queries

    scene.add_node("nfile", "file")
    scene.add_edge("nfile.outColor", "wood.bumpMap")
    report = _preview(scene, ["wood"], "aiStandardSurface")
    normal = report.get("wood").state["normal"]
    assert normal["is_normal"] and normal["scale"] == pytest.approx(0.37)
    assert queries.count("wood.bumpMult") == 1
    scene.attrs["wood.bumpMult"] = 0
    assert not revalidate_preview_material(report, "wood", cmds_module=scene).ok


def test_legacy_embedded_normal_scale_is_captured_and_revalidates():
    scene = FakeScene()
    scene.add_node("rsMat", "RedshiftMaterial")
    scene.add_node("legacy1", "RedshiftNormalMap")
    scene.add_node("sgR", "shadingEngine")
    scene.add_edge("rsMat.outColor", "sgR.surfaceShader")
    scene.add_edge("legacy1.outDisplacementVector", "rsMat.bump_input")
    scene.attrs["legacy1.tex0"] = "C:/textures/legacy.png"
    scene.attrs["legacy1.scale"] = 0.55
    queries = _record_get_attr(scene)
    report = _preview(scene, ["rsMat"], "aiStandardSurface")
    item = report.get("rsMat")

    assert item.state["normal"]["scale"] == pytest.approx(0.55)
    assert "legacy1.scale" in queries
    assert scene.write_calls == []

    outcome = revalidate_preview_material(
        report, "rsMat", "aiStandardSurface",
        ConfigLoader(), scene, Logger())
    assert outcome.ok

    scene.attrs["legacy1.scale"] = 0.62
    outcome = revalidate_preview_material(
        report, "rsMat", "aiStandardSurface",
        ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "normal" in outcome.reason.lower()


# --------------------------------------------------------------------------- #
# Revalidation
# --------------------------------------------------------------------------- #

def _fresh_report(scene, material="wood", target="aiOpenPBRSurface"):
    return _preview(scene, [material], target)


def test_revalidation_passes_for_unchanged_ready_material():
    scene = _ready_scene()
    report = _fresh_report(scene)
    outcome = revalidate_preview_material(
        report, "wood", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert outcome.ok
    assert scene.write_calls == []


def test_revalidation_rejects_replaced_same_name_node_uuid():
    scene = _ready_scene()
    report = _fresh_report(scene)
    scene.uuids["wood"] = "uuid-replacement"
    outcome = revalidate_preview_material(
        report, "wood", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "UUID changed" in outcome.reason


def test_revalidation_rejects_deleted_source_node():
    scene = _ready_scene()
    report = _fresh_report(scene)
    del scene.nodes["wood"]
    outcome = revalidate_preview_material(
        report, "wood", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "no longer exists" in outcome.reason


def test_revalidation_rejects_scene_change():
    scene = _ready_scene()
    report = _fresh_report(scene)
    scene.scene_name = "other_scene.mb"
    outcome = revalidate_preview_material(
        report, "wood", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "scene changed" in outcome.reason


def test_revalidation_rejects_target_change():
    scene = _ready_scene()
    report = _fresh_report(scene)
    outcome = revalidate_preview_material(
        report, "wood", "VRayMtl", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "target changed" in outcome.reason


def test_revalidation_rejects_new_blocking_lock_risk():
    scene = _ready_scene()
    report = _fresh_report(scene)
    scene.locks["sg1.surfaceShader"] = True
    outcome = revalidate_preview_material(
        report, "wood", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "locked" in outcome.reason or "blocking" in outcome.reason


def test_revalidation_rejects_new_unmapped_channel_risk():
    scene = _ready_scene()
    report = _fresh_report(scene, target="VRayMtl")
    assert report.get("wood").status == STATUS_READY
    scene.add_node("tex", "file")
    scene.add_edge("tex.outColor", "wood.subsurfaceRadius")
    outcome = revalidate_preview_material(
        report, "wood", "VRayMtl", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "new risk" in outcome.reason or "connections changed" in outcome.reason


def test_revalidation_rejects_sg_wiring_change():
    scene = _ready_scene()
    report = _fresh_report(scene)
    scene.add_node("sg2", "shadingEngine")
    scene.add_edge("wood.outColor", "sg2.surfaceShader")
    outcome = revalidate_preview_material(
        report, "wood", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "shading engine wiring changed" in outcome.reason


def test_revalidation_rejects_key_switch_change():
    scene = FakeScene()
    scene.add_node("vmat", "VRayMtl")
    scene.add_node("sg1", "shadingEngine")
    scene.add_edge("vmat.outColor", "sg1.surfaceShader")
    scene.attrs["vmat.useRoughness"] = 0
    report = _preview(scene, ["vmat"], "aiStandardSurface")
    assert report.get("vmat").status == STATUS_WARNING
    scene.attrs["vmat.useRoughness"] = 1
    outcome = revalidate_preview_material(
        report, "vmat", "aiStandardSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "key switch values changed" in outcome.reason


def test_revalidation_rejects_shared_topology_change():
    scene = _alpha_scene(shared=False)
    report = _preview(scene, ["matA"], "aiOpenPBRSurface")
    assert "alpha_luminance_change" in _codes(report.get("matA"))
    scene.add_edge("file12.outAlpha", "matB.diffuseRoughness")
    outcome = revalidate_preview_material(
        report, "matA", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "shared" in outcome.reason


def test_revalidation_rejects_shared_topology_change_without_new_finding():
    scene = _alpha_scene(shared=True)
    report = _preview(scene, ["matA"], "aiOpenPBRSurface")
    initial_codes = _codes(report.get("matA"))
    assert "alpha_luminance_shared" in initial_codes
    # Add a non-material downstream branch: the existing warning text stays the
    # same, but the shared topology fingerprint must still reject execution.
    scene.add_node("ramp1", "ramp")
    scene.add_edge("file12.outAlpha", "ramp1.inputs[0].color")
    outcome = revalidate_preview_material(
        report, "matA", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "shared texture state changed" in outcome.reason or \
        "shared texture topology changed" in outcome.reason


def test_revalidation_rejects_cc_topology_change():
    scene = _ready_scene()
    scene.add_node("cc1", "aiColorCorrect")
    scene.add_edge("cc1.outColor", "wood.baseColor")
    report = _preview(scene, ["wood"], "VRayMtl")
    assert report.get("wood").status == STATUS_READY
    # Replace the direct CC with an unsupported multi-hop chain.
    scene.remove_edge("cc1.outColor", "wood.baseColor")
    scene.add_node("layered1", "layeredTexture")
    scene.add_node("other1", "file")
    scene.history["layered1"] = ["cc1"]
    scene.add_edge("layered1.outColor", "wood.baseColor")
    scene.add_edge("cc1.outColor", "layered1.inputs[1].color")
    scene.add_edge("other1.outColor", "layered1.inputs[1].color")
    outcome = revalidate_preview_material(
        report, "wood", "VRayMtl", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert ("color correction topology changed" in outcome.reason
            or "new risk" in outcome.reason)
    assert "multi-hop CC chain" in outcome.reason


def test_revalidation_rejects_check_failure():
    scene = _ready_scene()
    report = _fresh_report(scene)
    scene.fail_connections.add("sg1.surfaceShader")
    outcome = revalidate_preview_material(
        report, "wood", "aiOpenPBRSurface", ConfigLoader(), scene, Logger())
    assert not outcome.ok
    assert "new blocking issue" in outcome.reason


def test_revalidation_rejects_blocked_and_skipped_previews():
    blocked_scene = _ready_scene()
    blocked_scene.locks["sg1.surfaceShader"] = True
    blocked_report = _fresh_report(blocked_scene)
    blocked = revalidate_preview_material(
        blocked_report, "wood", "aiOpenPBRSurface",
        ConfigLoader(), blocked_scene, Logger())
    assert not blocked.ok
    assert "Blocked" in blocked.reason

    skipped_scene = _ready_scene()
    skipped_report = _preview(
        skipped_scene, ["wood"], "aiStandardSurface")
    skipped = revalidate_preview_material(
        skipped_report, "wood", "aiStandardSurface",
        ConfigLoader(), skipped_scene, Logger())
    assert not skipped.ok
    assert "Skipped" in skipped.reason


# --------------------------------------------------------------------------- #
# Converter integration
# --------------------------------------------------------------------------- #

def test_preview_conversion_never_writes_scene(monkeypatch):
    scene = _ready_scene()
    monkeypatch.setattr(converter_module, "cmds", scene)
    converter = MaterialConverter(config=ConfigLoader(), logger=Logger())
    report = converter.preview_conversion(["wood"], "aiOpenPBRSurface")
    assert report.get("wood").status == STATUS_READY
    assert scene.write_calls == []
    assert scene.undo_calls == []


def test_convert_preview_skips_invalid_and_converts_remaining(monkeypatch):
    scene = _ready_scene("wood")
    scene.add_node("metal", "aiStandardSurface")
    scene.add_node("sg2", "shadingEngine")
    scene.add_edge("metal.outColor", "sg2.surfaceShader")
    scene.allow_undo = True
    monkeypatch.setattr(converter_module, "cmds", scene)
    converter = MaterialConverter(config=ConfigLoader(), logger=Logger())
    report = converter.preview_conversion(
        ["wood", "metal"], "aiOpenPBRSurface")
    assert [item.status for item in report.materials] == [STATUS_READY, STATUS_READY]

    # Replace wood with a same-name node (new UUID) after preview.
    scene.uuids["wood"] = "uuid-new-wood"
    converted_calls = []

    def fake_convert_one(mat, target):
        converted_calls.append((mat, target))
        return ConversionResult(
            material=mat, new_material=mat + "_aiPBR",
            created=True, converted=True, total_sgs=1, wired=1)

    monkeypatch.setattr(converter, "_convert_one_safe", fake_convert_one)
    results = converter.convert_preview(
        report, ["wood", "metal"], "aiOpenPBRSurface")

    assert results[0].skipped is True
    assert "preview revalidation failed" in results[0].reason
    assert "UUID changed" in results[0].reason
    assert results[1].converted is True
    assert converted_calls == [("metal", "aiOpenPBRSurface")]
    assert scene.write_calls == []
    assert [call.get("openChunk") for call in scene.undo_calls] == [True, None]


def test_convert_preview_target_mismatch_skips_without_conversion(monkeypatch):
    scene = _ready_scene()
    scene.allow_undo = True
    monkeypatch.setattr(converter_module, "cmds", scene)
    converter = MaterialConverter(config=ConfigLoader(), logger=Logger())
    report = converter.preview_conversion(["wood"], "aiOpenPBRSurface")
    called = []
    monkeypatch.setattr(
        converter, "_convert_one_safe",
        lambda mat, target: called.append(mat))
    results = converter.convert_preview(report, ["wood"], "VRayMtl")
    assert len(results) == 1
    assert results[0].skipped is True
    assert "target changed" in results[0].reason
    assert called == []
    assert scene.undo_calls == []


def test_direct_convert_all_still_converts_all_without_preview(monkeypatch):
    scene = _ready_scene()
    scene.allow_undo = True
    monkeypatch.setattr(converter_module, "cmds", scene)
    converter = MaterialConverter(config=ConfigLoader(), logger=Logger())
    called = []

    def fake_convert_one(mat, target):
        called.append((mat, target))
        return ConversionResult(
            material=mat, new_material=mat + "_aiPBR",
            created=True, converted=True, total_sgs=1, wired=1)

    monkeypatch.setattr(converter, "_convert_one_safe", fake_convert_one)
    results = converter.convert_all(["wood"], "aiOpenPBRSurface")
    assert results[0].converted is True
    assert called == [("wood", "aiOpenPBRSurface")]
    assert [call.get("openChunk") for call in scene.undo_calls] == [True, None]

def test_locked_unused_displacement_does_not_prevent_conversion():
    scene = _ready_scene()
    scene.locks["sg1.displacementShader"] = True
    assert _preview(scene, ["wood"], "VRayMtl").get("wood").status == STATUS_READY


def test_revalidation_rejects_unreadable_channel(monkeypatch):
    scene = _ready_scene()
    scene.attrs["wood.baseColor"] = (0.5, 0.5, 0.5)
    report = _preview(scene, ["wood"], "aiOpenPBRSurface")
    original = scene.listConnections

    def read(plug, **kwargs):
        if plug == "wood.baseColor":
            raise RuntimeError("connection unavailable")
        return original(plug, **kwargs)

    monkeypatch.setattr(scene, "listConnections", read)
    outcome = revalidate_preview_material(report, "wood", cmds_module=scene)
    assert not outcome.ok
    assert "connection unavailable" in outcome.reason
