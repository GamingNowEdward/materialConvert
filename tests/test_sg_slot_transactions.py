"""Pure-Python tests for shading engine slots and transactional wiring."""

import types
from unittest.mock import MagicMock

from material_convert.core.config.loader import ConfigLoader
from material_convert.core.conversion import converter as converter_module
from material_convert.core.conversion import displacement as displacement_module
from material_convert.core.conversion.attribute import TransferReport
from material_convert.core.conversion.converter import MaterialConverter
from material_convert.core.conversion.displacement import (
    DisplacementConverter,
    DisplacementPlan,
)
from material_convert.core.conversion.results import ConversionResult, TransferOutcome
from material_convert.core.logger import LogLevel, Logger


STANDARD_SLOTS = ("surfaceShader", "displacementShader")


class SlotConfig:
    def __init__(self, slots=None, short_names=None):
        self.slots = dict(slots or {})
        self.short_names = dict(short_names or {})

    def get_renderer_slots(self, renderer):
        return self.slots.get(renderer, STANDARD_SLOTS)

    def get_renderer_short_name(self, renderer):
        return self.short_names.get(renderer, renderer)


class FakeScene:
    """Small connection model shared by converter and displacement tests."""

    def __init__(self, initial=None, existing=None, mat_sgs=None):
        self.current = dict(initial or {})
        self.existing = set(existing or ())
        self.mat_sgs = dict(mat_sgs or {})
        self.list_errors = set()
        self.connect_errors = {}
        self.disconnect_errors = {}
        self.setattr_errors = {}
        self.shading_node_error = None
        self.attrs = {}
        self.created = []
        self.requested_names = []
        self.connect_calls = []
        self.disconnect_calls = []
        self.list_queries = []
        self.list_connections_calls = []

    def listConnections(self, plug, source=True, destination=False, plugs=False,
                        **kwargs):
        self.list_queries.append({
            "plug": plug,
            "source": source,
            "destination": destination,
            "plugs": plugs,
            **kwargs,
        })
        if plug in self.list_errors:
            raise RuntimeError("scene read failure")
        if kwargs.get("type") == "shadingEngine":
            return list(self.mat_sgs.get(plug, []))

        self.list_connections_calls.append((plug, source, destination, plugs))
        if not source:
            return []
        value = self.current.get(plug)
        if isinstance(value, (list, tuple)):
            conns = list(value)
        else:
            conns = [value] if value else []
        if not plugs:
            return [self._node(entry) for entry in conns]
        return conns

    @staticmethod
    def _node(plug):
        return (plug or "").split(".", 1)[0]

    def objExists(self, plug):
        node, _sep, attr = plug.partition(".")
        if attr in STANDARD_SLOTS:
            return True
        if plug in self.existing:
            return True
        if node.startswith("disp") and attr == "out":
            return True
        return attr in self.existing

    def getAttr(self, plug):
        value = self.attrs.get(plug, 1.0)
        if isinstance(value, Exception):
            raise value
        return value

    def setAttr(self, plug, *args, **kwargs):
        error = self.setattr_errors.get(plug)
        if error is not None:
            raise error
        self.attrs[plug] = args[0] if args else None

    def shadingNode(self, node_type, **kwargs):
        if self.shading_node_error is not None:
            raise self.shading_node_error
        name = "disp%d" % (len(self.created) + 1)
        self.created.append(name)
        self.requested_names.append(kwargs.get("name"))
        return name

    def connectAttr(self, src, dst, force=True):
        error = (self.connect_errors.get((src, dst))
                 or self.connect_errors.get(dst))
        if error is not None:
            raise error
        self.connect_calls.append((src, dst))
        self.current[dst] = src

    def disconnectAttr(self, src, dst):
        error = (self.disconnect_errors.get((src, dst))
                 or self.disconnect_errors.get(dst))
        if error is not None:
            raise error
        self.disconnect_calls.append((src, dst))
        if self.current.get(dst) == src:
            self.current.pop(dst, None)


def _install_scene(monkeypatch, scene):
    for module in (converter_module, displacement_module):
        for name in ("listConnections", "connectAttr", "disconnectAttr",
                     "objExists", "getAttr", "setAttr", "shadingNode"):
            if hasattr(scene, name):
                monkeypatch.setattr(module.cmds, name, getattr(scene, name))
    return scene


def _converter(slots=None, short_names=None):
    config = SlotConfig(slots=slots, short_names=short_names)
    return MaterialConverter(config=config, logger=Logger())


# --------------------------------------------------------------------------- #
# Converter helpers and SG slots
# --------------------------------------------------------------------------- #

def test_resolve_renderer_slots_is_config_driven_and_mock_safe():
    conv = _converter(slots={"custom": ("customSurface", "customDisplacement")})
    assert conv._resolve_renderer_slots("custom") == (
        "customSurface", "customDisplacement")
    assert conv._resolve_renderer_slots("missing") == STANDARD_SLOTS

    no_getter = MaterialConverter(config=types.SimpleNamespace(), logger=Logger())
    assert no_getter._resolve_renderer_slots("missing") == STANDARD_SLOTS

    mock_config = MagicMock()
    mock_conv = MaterialConverter(config=mock_config, logger=Logger())
    assert mock_conv._resolve_renderer_slots("anything") == STANDARD_SLOTS
    mock_config.get_renderer_slots.return_value = ("slotA", "slotB")
    assert mock_conv._resolve_renderer_slots("anything") == ("slotA", "slotB")


def test_find_shading_engines_deduplicates_preserving_order(monkeypatch):
    calls = []

    def list_connections(plug, type=None, **kwargs):
        calls.append((plug, type))
        return ["sg2", "sg1", "sg2", "sg3", "sg1"]

    monkeypatch.setattr(converter_module.cmds, "listConnections", list_connections)
    conv = _converter()
    sgs, ok = conv._find_shading_engines("mat", "outColor")

    assert ok is True
    assert sgs == ["sg2", "sg1", "sg3"]
    assert calls == [("mat.outColor", "shadingEngine")]


def test_commit_uses_target_slot_and_disconnects_only_source_owner(monkeypatch):
    slots = {
        "sourceR": STANDARD_SLOTS,
        "targetR": ("targetSurface", "targetDisplacement"),
    }
    initial = {
        "sg1.surfaceShader": "src.outColor",
        "sg1.otherRendererSlot": "other.outColor",
    }
    scene = _install_scene(monkeypatch, FakeScene(
        initial,
        existing={"sg1.targetSurface", "sg1.targetDisplacement"},
    ))
    conv = _converter(slots=slots)
    result = ConversionResult(material="src", total_sgs=1)

    conv._commit_shading_engines(
        result, "src", "new", ["sg1"],
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted is True
    assert result.wired == 1
    assert scene.current["sg1.targetSurface"] == "new.outColor"
    assert "sg1.surfaceShader" not in scene.current
    assert scene.current["sg1.otherRendererSlot"] == "other.outColor"
    assert ("src.outColor", "sg1.surfaceShader") in scene.disconnect_calls
    assert not any(dst == "sg1.otherRendererSlot"
                   for _src, dst in scene.disconnect_calls)


def test_surface_commit_preserves_all_unplanned_displacement_slots(monkeypatch):
    slots = {
        "sourceR": ("sourceSurface", "sourceDisp"),
        "targetR": ("targetSurface", "targetDisp"),
    }
    displacement = {
        "sg1.displacementShader": "src.outColorR",
        "sg1.sourceDisp": "src.outColorG",
        "sg1.targetDisp": "src.outColorB",
    }
    scene = _install_scene(monkeypatch, FakeScene(
        {**displacement, "sg1.sourceSurface": "src.outColor"},
        existing={"sg1.sourceSurface", "sg1.targetSurface", *displacement},
    ))
    result = ConversionResult(material="src", total_sgs=1)
    _converter(slots=slots)._commit_shading_engines(
        result, "src", "new", ["sg1"],
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted
    assert scene.disconnect_calls == [("src.outColor", "sg1.sourceSurface")]
    assert scene.current == {**displacement, "sg1.targetSurface": "new.outColor"}


def test_target_specific_slot_falls_back_to_standard_when_absent(monkeypatch):
    slots = {
        "sourceR": STANDARD_SLOTS,
        "targetR": ("targetSurface", "targetDisplacement"),
    }
    scene = _install_scene(monkeypatch, FakeScene(
        {"sg1.surfaceShader": "src.outColor"}, existing=set()))
    conv = _converter(slots=slots)
    result = ConversionResult(material="src", total_sgs=1)

    conv._commit_shading_engines(
        result, "src", "new", ["sg1"],
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted is True
    assert scene.current["sg1.surfaceShader"] == "new.outColor"
    assert ("new.outColor", "sg1.targetSurface") not in scene.connect_calls


def test_commit_refuses_to_overwrite_unrelated_third_party(monkeypatch):
    slots = {
        "sourceR": STANDARD_SLOTS,
        "targetR": ("targetSurface", "targetDisplacement"),
    }
    initial = {
        "sg1.surfaceShader": "src.outColor",
        "sg1.targetSurface": "other.outColor",
    }
    scene = _install_scene(monkeypatch, FakeScene(
        initial, existing={"sg1.targetSurface", "sg1.targetDisplacement"}))
    conv = _converter(slots=slots)
    result = ConversionResult(material="src", total_sgs=1)

    conv._commit_shading_engines(
        result, "src", "new", ["sg1"],
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted is False
    assert result.wired == 0
    assert result.unwired is True
    assert result.sg_failures
    assert "unrelated node other" in result.sg_failures[0]["reason"]
    assert scene.connect_calls == []
    assert scene.disconnect_calls == []
    assert scene.current == initial


def test_failed_commit_rolls_back_custom_source_and_target_slots(monkeypatch):
    slots = {
        "sourceR": STANDARD_SLOTS,
        "targetR": ("targetSurface", "targetDisplacement"),
    }
    initial = {
        "sg1.surfaceShader": "src.outColor",
        "sg2.surfaceShader": "src.outColor",
        "sg1.displacementShader": "src.outColorR",
        "sg1.otherRendererSlot": "other.outColor",
    }
    scene = _install_scene(monkeypatch, FakeScene(
        initial,
        existing={
            "sg1.targetSurface", "sg1.targetDisplacement",
            "sg2.targetSurface", "sg2.targetDisplacement",
        },
    ))
    scene.connect_errors["sg2.targetSurface"] = RuntimeError("locked")
    conv = _converter(slots=slots)
    result = ConversionResult(material="src", total_sgs=2)

    conv._commit_shading_engines(
        result, "src", "new", ["sg1", "sg2"],
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted is False
    assert result.restored is True
    assert result.wired == 0
    assert result.wired_before_rollback == 1
    assert [item["sg"] for item in result.sg_failures] == ["sg2"]
    assert scene.current["sg1.surfaceShader"] == "src.outColor"
    assert "sg1.targetSurface" not in scene.current
    assert scene.current["sg2.surfaceShader"] == "src.outColor"
    assert scene.current["sg1.displacementShader"] == "src.outColorR"
    assert ("src.outColorR", "sg1.displacementShader") not in scene.disconnect_calls
    assert scene.current["sg1.otherRendererSlot"] == "other.outColor"


def test_snapshot_aborts_when_custom_target_slot_cannot_be_read(monkeypatch):
    slots = {
        "sourceR": STANDARD_SLOTS,
        "targetR": ("targetSurface", "targetDisplacement"),
    }
    initial = {"sg1.surfaceShader": "src.outColor"}
    scene = _install_scene(monkeypatch, FakeScene(
        initial, existing={"sg1.targetSurface", "sg1.targetDisplacement"}))
    scene.list_errors.add("sg1.targetSurface")
    conv = _converter(slots=slots)
    result = ConversionResult(material="src", total_sgs=1)

    conv._commit_shading_engines(
        result, "src", "new", ["sg1"],
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted is False
    assert result.reason == "failed to snapshot shading engine wiring"
    assert scene.connect_calls == []
    assert scene.current == initial


# --------------------------------------------------------------------------- #
# Displacement slots and queries
# --------------------------------------------------------------------------- #

def _disp_configs():
    source = types.SimpleNamespace(
        displacement_node_type="RedshiftDisplacement",
        displacement_texture="texMap",
        displacement_scale="scale",
    )
    target = types.SimpleNamespace(
        displacement_node_type="PxrDisplace",
        displacement_texture="displacementTexture",
        displacement_scale="scale",
        displacement_output="out",
    )
    return source, target


def _disp_converter(monkeypatch, scene, slots=None, short_names=None):
    _install_scene(monkeypatch, scene)
    conv = MaterialConverter(
        config=SlotConfig(slots=slots, short_names=short_names), logger=Logger())
    monkeypatch.setattr(conv.disp_converter.utils, "smart_connect",
                        lambda src, dst, logger=None: True)
    return conv


def test_displacement_reads_source_specific_slot_with_destination_false(monkeypatch):
    scene = FakeScene({
        "sg1.srcDispSlot": "srcDisp.displacement",
        "srcDisp.texMap": "tex1.outAlpha",
    }, existing={"sg1.srcDispSlot", "srcDisp.texMap", "srcDisp.scale"})
    scene.attrs["srcDisp.scale"] = 0.5
    slots = {"sourceR": ("srcSurfaceSlot", "srcDispSlot"),
             "targetR": ("tgtSurfaceSlot", "tgtDispSlot")}
    conv = _disp_converter(monkeypatch, scene, slots=slots)
    source_cfg, target_cfg = _disp_configs()

    plan = conv.disp_converter.prepare(
        "mat", "new", source_cfg, target_cfg, "targetR", ["sg1"],
        source_renderer="sourceR")

    assert plan.ok is True
    assert plan.entries == [{"sg": "sg1", "node": "disp1", "output": "out"}]
    assert plan.slots == {"sg1": "displacementShader"}
    assert plan.source_slots == {"sg1": "srcDispSlot"}
    assert scene.list_queries
    assert all(query["destination"] is False for query in scene.list_queries)
    assert any(query["plug"] == "sg1.srcDispSlot" for query in scene.list_queries)
    assert any(query["plug"] == "srcDisp.texMap" for query in scene.list_queries)


def test_direct_material_displacement_query_uses_destination_false(monkeypatch):
    scene = FakeScene({"mat.displacement": "tex1.outAlpha"},
                      existing={"mat.displacement"})
    conv = _disp_converter(monkeypatch, scene)
    source_cfg = types.SimpleNamespace(
        displacement_node_type="",
        displacement_texture="displacement",
        displacement_scale="displacementScale",
    )

    data, ok = conv.disp_converter._collect("mat", "sg1", source_cfg)

    assert ok is True
    assert data["texture_plug"] == "tex1.outAlpha"
    assert scene.list_queries
    assert all(query["destination"] is False for query in scene.list_queries)


def test_displacement_moves_to_target_slot_and_disconnects_old_owner(monkeypatch):
    slots = {"sourceR": STANDARD_SLOTS,
             "targetR": ("targetSurface", "targetDispSlot")}
    scene = FakeScene({
        "sg1.surfaceShader": "src.outColor",
        "sg1.displacementShader": "srcDisp.outColor",
        "sg1.otherRendererSlot": "other.outColor",
        "srcDisp.texMap": "tex1.outAlpha",
    }, existing={"sg1.targetSurface", "sg1.targetDispSlot",
                 "srcDisp.texMap", "srcDisp.scale"})
    scene.attrs["srcDisp.scale"] = 0.5
    conv = _disp_converter(
        monkeypatch, scene, slots=slots,
        short_names={"targetR": "rm"})
    source_cfg, target_cfg = _disp_configs()
    plan = conv.disp_converter.prepare(
        "src", "new", source_cfg, target_cfg, "targetR", ["sg1"],
        source_renderer="sourceR")
    assert plan.ok is True
    assert scene.requested_names == ["src_rmDisp"]

    result = ConversionResult(material="src", total_sgs=1)
    conv._commit_shading_engines(
        result, "src", "new", ["sg1"], disp_plan=plan,
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted is True
    assert result.wired == 1
    assert scene.current["sg1.targetSurface"] == "new.outColor"
    assert scene.current["sg1.targetDispSlot"] == "disp1.out"
    assert "sg1.surfaceShader" not in scene.current
    assert "sg1.displacementShader" not in scene.current
    assert scene.current["sg1.otherRendererSlot"] == "other.outColor"
    assert ("srcDisp.outColor", "sg1.displacementShader") in scene.disconnect_calls
    assert not any(dst == "sg1.otherRendererSlot"
                   for _src, dst in scene.disconnect_calls)


def test_displacement_target_slot_missing_falls_back_to_standard(monkeypatch):
    slots = {"sourceR": STANDARD_SLOTS,
             "targetR": ("targetSurface", "targetDispSlot")}
    scene = FakeScene({
        "sg1.surfaceShader": "src.outColor",
        "sg1.displacementShader": "srcDisp.outColor",
        "srcDisp.texMap": "tex1.outAlpha",
    }, existing={"srcDisp.texMap", "srcDisp.scale"})
    conv = _disp_converter(monkeypatch, scene, slots=slots)
    source_cfg, target_cfg = _disp_configs()

    plan = conv.disp_converter.prepare(
        "src", "new", source_cfg, target_cfg, "targetR", ["sg1"],
        source_renderer="sourceR")
    result = ConversionResult(material="src", total_sgs=1)
    conv._commit_shading_engines(
        result, "src", "new", ["sg1"], disp_plan=plan,
        source_renderer="sourceR", target_renderer="targetR")

    assert plan.slots == {"sg1": "displacementShader"}
    assert result.converted is True
    assert scene.current["sg1.displacementShader"] == "disp1.out"


def test_displacement_failure_rolls_back_surface_slots(monkeypatch):
    slots = {"sourceR": STANDARD_SLOTS,
             "targetR": ("targetSurface", "targetDispSlot")}
    initial = {
        "sg1.surfaceShader": "src.outColor",
        "sg1.displacementShader": "srcDisp.outColor",
        "sg1.otherRendererSlot": "other.outColor",
        "srcDisp.texMap": "tex1.outAlpha",
    }
    scene = FakeScene(initial, existing={
        "sg1.targetSurface", "sg1.targetDispSlot",
        "srcDisp.texMap", "srcDisp.scale"})
    conv = _disp_converter(monkeypatch, scene, slots=slots)
    source_cfg, target_cfg = _disp_configs()
    plan = conv.disp_converter.prepare(
        "src", "new", source_cfg, target_cfg, "targetR", ["sg1"],
        source_renderer="sourceR")
    scene.connect_errors["sg1.targetDispSlot"] = RuntimeError("locked")

    result = ConversionResult(material="src", total_sgs=1)
    conv._commit_shading_engines(
        result, "src", "new", ["sg1"], disp_plan=plan,
        source_renderer="sourceR", target_renderer="targetR")

    assert result.converted is False
    assert result.restored is True
    assert result.reason == "shading engine commit failed"
    assert "sg1.targetDispSlot" in result.sg_failures[0]["reason"]
    assert scene.current["sg1.surfaceShader"] == "src.outColor"
    assert scene.current["sg1.displacementShader"] == "srcDisp.outColor"
    assert "sg1.targetSurface" not in scene.current
    assert "sg1.targetDispSlot" not in scene.current
    assert scene.current["sg1.otherRendererSlot"] == "other.outColor"


def test_displacement_refuses_unrelated_destination_slot_connection(monkeypatch):
    slots = {"sourceR": STANDARD_SLOTS,
             "targetR": ("targetSurface", "targetDispSlot")}
    scene = FakeScene({
        "sg1.displacementShader": "srcDisp.outColor",
        "sg1.targetDispSlot": "otherDisp.out",
        "srcDisp.texMap": "tex1.outAlpha",
    }, existing={"sg1.targetDispSlot", "srcDisp.texMap", "srcDisp.scale"})
    conv = _disp_converter(monkeypatch, scene, slots=slots)
    source_cfg, target_cfg = _disp_configs()

    plan = conv.disp_converter.prepare(
        "src", "new", source_cfg, target_cfg, "targetR", ["sg1"],
        source_renderer="sourceR")

    assert plan.ok is False
    assert any("refusing to overwrite sg1.targetDispSlot" in item
               for item in plan.critical)
    assert scene.created == []
    assert scene.connect_calls == []
    assert scene.current["sg1.targetDispSlot"] == "otherDisp.out"


def test_valid_displacement_is_reported_when_target_has_no_config(monkeypatch):
    scene = FakeScene({
        "sg1.displacementShader": "srcDisp.outColor",
        "srcDisp.texMap": "tex1.outAlpha",
    }, existing={"srcDisp.texMap", "srcDisp.scale"})
    conv = _disp_converter(monkeypatch, scene)
    source_cfg, _target_cfg = _disp_configs()
    target_cfg = types.SimpleNamespace(
        displacement_node_type="",
        displacement_texture="",
        displacement_scale="scale",
        displacement_output="displacement",
    )

    plan = conv.disp_converter.prepare(
        "src", "new", source_cfg, target_cfg, "targetR", ["sg1"],
        source_renderer="sourceR")

    assert plan.ok is True
    assert plan.entries == []
    assert plan.skipped == 1
    assert any("valid source displacement was not converted" in issue
               for issue in plan.issues)
    assert scene.created == []


def test_native_displacement_on_wrong_slot_is_reported(monkeypatch):
    slots = {"sourceR": ("srcSurface", "srcDispSlot"),
             "targetR": ("tgtSurface", "tgtDispSlot")}
    scene = FakeScene({
        "sg1.srcDispSlot": "srcDisp.displacement",
        "srcDisp.displacement": "tex1.outAlpha",
    }, existing={"sg1.srcDispSlot", "sg1.tgtDispSlot",
                 "srcDisp.displacement", "srcDisp.scale"})
    conv = _disp_converter(monkeypatch, scene, slots=slots)
    native = lambda: types.SimpleNamespace(
        displacement_node_type="displacementShader",
        displacement_texture="displacement",
        displacement_scale="scale",
        displacement_output="displacement",
    )

    plan = conv.disp_converter.prepare(
        "src", "new", native(), native(), "targetR", ["sg1"],
        source_renderer="sourceR")

    assert plan.ok is True
    assert plan.entries == []
    assert any("valid native displacement remains on srcDispSlot" in issue
               for issue in plan.issues)
    assert scene.created == []


# --------------------------------------------------------------------------- #
# Material conversion integration: source_mat keyword and alpha guard
# --------------------------------------------------------------------------- #

class _MaterialStub:
    def __init__(self, metallic_model=None):
        self.material_output = "outColor"
        self.short_name = "ai"
        self.metallic_model = {} if metallic_model is None else metallic_model
        self.uiPanel_display_name = "Stub Material"
        self.node_type = "stub"
        self.limitations = ()
        self.fold_weight = ()

    def get_inverts(self):
        return {}

    def get_maya_attr(self, common_attr):
        return ""

    def folds_weight(self, common_attr):
        return False


class _ConvertConfig:
    def __init__(self, materials, renderers, slots=None):
        self.materials = dict(materials)
        self.renderers = dict(renderers)
        self.slots = dict(slots or {})

    def get_material_config(self, node_type):
        return self.materials.get(node_type)

    def get_renderer_name(self, node_type):
        return self.renderers.get(node_type, "unknown")

    def get_display_name(self, node_type):
        return node_type

    def get_renderer_slots(self, renderer):
        return self.slots.get(renderer, STANDARD_SLOTS)


class _RecordingAttr:
    def __init__(self, alpha_issues=None):
        self.report = TransferReport()
        self.transfer_calls = []
        self.alpha_calls = []
        self.alpha_issues = list(alpha_issues or [])

    def collect_attrs(self, mat, source_config):
        return {}

    def transfer_all(self, *args, **kwargs):
        self.transfer_calls.append((args, kwargs))
        return self.report

    def apply_alpha_luminance(self, target_mat, target_renderer, target_config):
        self.alpha_calls.append((target_mat, target_renderer, target_config))
        return list(self.alpha_issues)


def _run_convert(monkeypatch, source_model, source_renderer, target_renderer):
    scene = FakeScene({"sg1.surfaceShader": "src.outColor"})
    _install_scene(monkeypatch, scene)
    source_cfg = _MaterialStub(source_model)
    target_cfg = _MaterialStub()
    config = _ConvertConfig(
        {"srcMat": source_cfg, "tgtMat": target_cfg},
        {"srcMat": source_renderer, "tgtMat": target_renderer},
    )
    conv = MaterialConverter(config=config, logger=Logger())
    attr = _RecordingAttr(alpha_issues=["metallic: alphaIsLuminance not enabled"])
    conv.attr_converter = attr
    conv.cc_converter.collect_chains = lambda *args, **kwargs: {}
    conv.bump_converter.reset_index = lambda: None
    conv.bump_converter.reuse_existing = lambda *args, **kwargs: TransferOutcome(ok=True)
    conv.bump_converter.convert = lambda *args, **kwargs: TransferOutcome(ok=True)
    conv.disp_converter.prepare = lambda *args, **kwargs: DisplacementPlan()
    conv.disp_converter.apply = lambda plan: []
    monkeypatch.setattr(conv, "_find_shading_engines",
                        lambda *args, **kwargs: (["sg1"], True))
    monkeypatch.setattr(converter_module.node_utils, "identify_node_type",
                        lambda *args, **kwargs: "srcMat")
    monkeypatch.setattr(converter_module.node_utils, "create_target_material",
                        lambda *args, **kwargs: "src_ai")
    monkeypatch.setattr(converter_module, "apply_prerequisites",
                        lambda *args, **kwargs: True)
    result = conv.convert("src", "tgtMat")
    return result, attr


def test_transfer_all_receives_source_mat_keyword(monkeypatch):
    result, attr = _run_convert(
        monkeypatch, {}, "sourceR", "targetR")

    assert result.converted is True
    assert attr.transfer_calls
    _args, kwargs = attr.transfer_calls[0]
    assert kwargs["source_mat"] == "src"


def test_metallic_model_cross_renderer_skips_alpha_luminance(monkeypatch):
    result, attr = _run_convert(
        monkeypatch, {"mode_attr": "specularFresnelMode"},
        "sourceR", "targetR")

    assert result.converted is True
    assert attr.alpha_calls == []
    assert result.issues == []


def test_metallic_model_same_renderer_still_runs_alpha_luminance(monkeypatch):
    result, attr = _run_convert(
        monkeypatch, {"mode_attr": "specularFresnelMode"},
        "sourceR", "sourceR")

    assert result.converted is True
    assert len(attr.alpha_calls) == 1


def test_empty_metallic_model_cross_renderer_runs_alpha_luminance(monkeypatch):
    result, attr = _run_convert(monkeypatch, {}, "sourceR", "targetR")

    assert result.converted is True
    assert len(attr.alpha_calls) == 1


def test_metallic_model_guard_accepts_only_nonempty_dict_not_magicmock():
    guard = MaterialConverter._metallic_model_alpha_guard

    assert guard(types.SimpleNamespace(metallic_model={"mode_attr": "m"}),
                 "a", "b") is True
    assert guard(types.SimpleNamespace(metallic_model={}), "a", "b") is False
    assert guard(types.SimpleNamespace(metallic_model=None), "a", "b") is False
    assert guard(types.SimpleNamespace(metallic_model=["mode_attr"]),
                 "a", "b") is False
    assert guard(types.SimpleNamespace(metallic_model={"mode_attr": "m"}),
                 "a", "a") is False

    unconfigured = MagicMock()
    assert guard(unconfigured, "a", "b") is False
    unconfigured.metallic_model = {"mode_attr": "m"}
    assert guard(unconfigured, "a", "b") is True


def test_convert_all_exposes_texture_stats_scope_wrapper():
    assert hasattr(MaterialConverter.convert_all, "__wrapped__")
    assert MaterialConverter.convert_all.__wrapped__.__name__ == "convert_all"
