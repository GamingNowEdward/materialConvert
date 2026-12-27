import pytest
import maya.cmds as cmds

from material_convert.core.builder.batch_builder import BatchBuilder
from material_convert.core.builder.context import BuilderContext
from material_convert.core.builder.material_builder import MaterialBuilder
from material_convert.core.config.loader import ConfigLoader
from material_convert.core.logger import LogLevel, Logger
from material_convert.core.scene import texture_stats
from material_convert.core.scene.prerequisites import PrerequisiteOutcome
import material_convert.core.builder.material_builder as material_builder_module


class FakeMaya:
    def __init__(self):
        self.created = []
        self.connections = []
        self.set_attrs = []
        self.selected = []
        self.sets_calls = []
        self.undo_calls = []
        self.loaded_plugins = []
        self.counter = 0
        self.attribute_exists = None
        self.setattr_failures = set()
        self.connect_failures = {}

    def _name(self, prefix):
        self.counter += 1
        return f"{prefix}_{self.counter}"

    def undoInfo(self, **kwargs):
        self.undo_calls.append(kwargs)

    def pluginInfo(self, *args, **kwargs):
        return True

    def loadPlugin(self, name):
        self.loaded_plugins.append(name)

    def shadingNode(self, node_type, name=None, **kwargs):
        node = self._name(name or node_type)
        self.created.append((node_type, node, kwargs))
        return node

    def sets(self, nodes=None, **kwargs):
        name = kwargs.get("name")
        if kwargs.get("renderable"):
            self.sets_calls.append(("renderable", name))
            return name or self._name("sg")
        self.sets_calls.append(("set", name, list(nodes or [])))
        return name or self._name("set")

    def select(self, *args, **kwargs):
        self.selected.append(args)

    def setAttr(self, plug, *args, **kwargs):
        if plug in self.setattr_failures:
            raise RuntimeError(f"locked: {plug}")
        self.set_attrs.append((plug, args, kwargs))

    def attributeQuery(self, attr, node=None, exists=False, **kwargs):
        if self.attribute_exists is not None:
            return self.attribute_exists(attr, node)
        return True

    def connectAttr(self, src, dst, force=False):
        if dst in self.connect_failures:
            raise RuntimeError(self.connect_failures[dst])
        self.connections.append((src, dst))

    def isConnected(self, src, dst):
        return (src, dst) in self.connections


@pytest.fixture
def fake_maya(monkeypatch):
    fake = FakeMaya()
    for name in (
        "undoInfo", "pluginInfo", "loadPlugin", "shadingNode", "sets",
        "select", "setAttr", "attributeQuery", "connectAttr", "isConnected",
    ):
        monkeypatch.setattr(cmds, name, getattr(fake, name))
    return fake


def _make_builder(log=None, config=None):
    log = log or Logger()
    ctx = BuilderContext(logger=log, config_loader=config)
    return MaterialBuilder(ctx, logger=log), log


def test_unloaded_plugin_stops_build_before_node_creation(fake_maya, monkeypatch):
    builder, _ = _make_builder()
    monkeypatch.setattr(cmds, "pluginInfo", lambda *args, **kwargs: False)
    with pytest.raises(RuntimeError, match="remains unloaded"):
        builder.build("PxrSurface", "hero", {}, use_qss=False, use_full_chain=False)
    assert fake_maya.loaded_plugins
    assert not fake_maya.created


def test_material_output_attribute_drives_shading_engine(fake_maya, monkeypatch):
    builder, log = _make_builder()
    cfg = builder.config.get_material_config("aiStandardSurface")
    monkeypatch.setattr(cfg, "material_output", "customOut")
    monkeypatch.setattr(
        builder.config, "get_material_config",
        lambda node_type: cfg if node_type == "aiStandardSurface" else None,
    )

    mat = builder.build(
        "aiStandardSurface", "hero", {}, use_qss=False, use_full_chain=False)

    assert (f"{mat}.customOut", f"{mat}SG.surfaceShader") in fake_maya.connections
    assert not any(src.endswith(".outColor") and dst.endswith(".surfaceShader")
                   for src, dst in fake_maya.connections)


def test_renderer_slots_are_used_when_present(fake_maya, monkeypatch):
    builder, log = _make_builder()
    monkeypatch.setattr(
        builder.config, "get_renderer_slots",
        lambda renderer: ("customSurface", "customDisplacement"),
    )
    fake_maya.attribute_exists = lambda attr, node: True

    mat = builder.build(
        "aiStandardSurface", "hero",
        {"displacementTexture": "C:/tex/disp.png"},
        use_qss=False, use_full_chain=False,
    )

    sg = f"{mat}SG"
    assert (f"{mat}.outColor", f"{sg}.customSurface") in fake_maya.connections
    assert (f"{mat}.outColor", f"{sg}.surfaceShader") not in fake_maya.connections
    disp_nodes = [node for node_type, node, _ in fake_maya.created
                  if node_type == "displacementShader"]
    assert len(disp_nodes) == 1
    assert (f"{disp_nodes[0]}.displacement",
            f"{sg}.customDisplacement") in fake_maya.connections
    assert (f"{disp_nodes[0]}.displacement",
            f"{sg}.displacementShader") not in fake_maya.connections


def test_dedicated_slots_fall_back_to_standard_when_missing(fake_maya, monkeypatch):
    builder, log = _make_builder()
    monkeypatch.setattr(
        builder.config, "get_renderer_slots",
        lambda renderer: ("customSurface", "customDisplacement"),
    )
    fake_maya.attribute_exists = lambda attr, node: attr not in (
        "customSurface", "customDisplacement")

    mat = builder.build(
        "aiStandardSurface", "hero",
        {"displacementTexture": "C:/tex/disp.png"},
        use_qss=False, use_full_chain=False,
    )

    sg = f"{mat}SG"
    assert (f"{mat}.outColor", f"{sg}.surfaceShader") in fake_maya.connections
    assert (f"{mat}.outColor", f"{sg}.customSurface") not in fake_maya.connections
    disp_nodes = [node for node_type, node, _ in fake_maya.created
                  if node_type == "displacementShader"]
    assert len(disp_nodes) == 1
    assert (f"{disp_nodes[0]}.displacement",
            f"{sg}.displacementShader") in fake_maya.connections
    assert (f"{disp_nodes[0]}.displacement",
            f"{sg}.customDisplacement") not in fake_maya.connections
    warnings = [record.message for record in log.poll(0)
                if record.level == LogLevel.WARN]
    assert any("customSurface" in message and "falling back" in message
               for message in warnings)
    assert any("customDisplacement" in message and "falling back" in message
               for message in warnings)


def test_supplied_channel_without_mapping_is_reported_as_issue(
        fake_maya, monkeypatch):
    builder, log = _make_builder()
    cfg = builder.config.get_material_config("aiStandardSurface")
    attr_map = dict(cfg.attr_map)
    attr_map.pop("opacity")
    monkeypatch.setattr(cfg, "attr_map", attr_map)

    builder.build(
        "aiStandardSurface", "hero",
        {"opacity": "C:/tex/opacity.png"},
        use_qss=False, use_full_chain=False,
    )

    assert any("opacity: no target attribute mapping" in issue
               for issue in builder.last_build_issues)


def test_unsupported_input_channel_is_reported_as_issue(fake_maya):
    builder, log = _make_builder()

    builder.build(
        "aiStandardSurface", "hero",
        {"mysteryChannel": "C:/tex/mystery.png"},
        use_qss=False, use_full_chain=False,
    )

    assert any("mysteryChannel: unsupported builder channel" in issue
               for issue in builder.last_build_issues)
    assert not any(node_type == "file" for node_type, _node, _kwargs in fake_maya.created)


def test_missing_bump_and_displacement_config_report_issues(
        fake_maya, monkeypatch):
    builder, log = _make_builder()
    monkeypatch.setattr(builder.config, "get_bump_normal_config", lambda renderer: None)
    cfg = builder.config.get_material_config("aiStandardSurface")
    monkeypatch.setattr(cfg, "displacement_node_type", "")
    monkeypatch.setattr(cfg, "displacement_texture", "")

    builder.build(
        "aiStandardSurface", "hero",
        {"normal_bump": "C:/tex/normal.png",
         "displacementTexture": "C:/tex/disp.png"},
        use_qss=False, use_full_chain=False,
    )

    assert any("normal_bump: no bump/normal config" in issue
               for issue in builder.last_build_issues)
    assert any("displacementTexture: no displacement configuration" in issue
               for issue in builder.last_build_issues)


def test_scalar_channel_applies_builder_prerequisites(fake_maya, monkeypatch):
    builder, log = _make_builder()
    cfg = builder.config.get_material_config("aiStandardSurface")
    monkeypatch.setattr(
        cfg, "builder_prerequisites",
        {"specularRoughness": {"attribute": "scalarSwitch", "value": 7}},
    )

    mat = builder.build(
        "aiStandardSurface", "hero",
        {"specularRoughness": "C:/tex/rough.png"},
        use_qss=False, use_full_chain=False,
    )

    assert any(plug == f"{mat}.scalarSwitch" and args == (7,)
               for plug, args, kwargs in fake_maya.set_attrs)
    assert builder.last_build_issues == []


def test_scalar_prerequisite_failure_is_reported_as_issue(
        fake_maya, monkeypatch):
    builder, log = _make_builder()
    cfg = builder.config.get_material_config("aiStandardSurface")
    monkeypatch.setattr(
        cfg, "builder_prerequisites",
        {"specularRoughness": {"attribute": "scalarSwitch", "value": 7}},
    )
    monkeypatch.setattr(
        material_builder_module, "apply_prerequisite_dict",
        lambda *args, **kwargs: PrerequisiteOutcome(
            ok=False, failures=["M_hero.scalarSwitch=7 (locked)"]),
    )

    builder.build(
        "aiStandardSurface", "hero",
        {"specularRoughness": "C:/tex/rough.png"},
        use_qss=False, use_full_chain=False,
    )

    assert any("specularRoughness: prerequisite failed" in issue
               for issue in builder.last_build_issues)
    warns = [record.message for record in log.poll(0)
             if record.level == LogLevel.WARN]
    assert any("scalarSwitch" in message for message in warns)


def test_pxr_surface_metallic_model_receives_built_inputs(
        fake_maya, monkeypatch):
    builder, log = _make_builder()
    captured = {}

    def fake_apply_metallic(mat_config, m_node, inputs, logger):
        captured["mat_config"] = mat_config
        captured["m_node"] = m_node
        captured["inputs"] = inputs
        captured["logger"] = logger
        return {"baseColor", "metallic"}, ["metallic-model issue"]

    monkeypatch.setattr(
        material_builder_module, "apply_metallic", fake_apply_metallic)

    mat = builder.build(
        "PxrSurface", "hero",
        {"baseColor": "C:/tex/color.png", "metallic": "C:/tex/metal.png"},
        use_qss=False, use_full_chain=False,
    )

    assert captured["m_node"] == mat
    assert captured["logger"] is log
    inputs = captured["inputs"]
    assert inputs["baseColor"]["value"] == "C:/tex/color.png"
    assert inputs["metallic"]["value"] == "C:/tex/metal.png"
    base_connection = inputs["baseColor"]["connection"]
    metal_connection = inputs["metallic"]["connection"]
    assert base_connection.endswith(".outColor")
    assert metal_connection.endswith(".outColorR")
    assert builder.last_build_issues == ["metallic-model issue"]

    file_nodes = [node for node_type, node, _kwargs in fake_maya.created
                  if node_type == "file"]
    assert len(file_nodes) == 2
    metal_file = metal_connection.split(".", 1)[0]
    base_file = base_connection.split(".", 1)[0]
    assert metal_file in file_nodes and base_file in file_nodes
    assert metal_file != base_file
    assert any(args[:1] == ("C:/tex/metal.png",)
               for plug, args, kwargs in fake_maya.set_attrs
               if plug == f"{metal_file}.fileTextureName")
    assert not any(plug == f"{metal_file}.alphaIsLuminance"
                   for plug, args, kwargs in fake_maya.set_attrs)
    assert any(dst.startswith(f"{metal_file}.")
               for src, dst in fake_maya.connections)
    created_types = [node_type for node_type, _node, _kwargs in fake_maya.created]
    assert created_types.count("file") == 2
    assert "ramp" not in created_types
    assert "PxrMetallicWorkflow" not in created_types
    assert not any("no target attribute mapping" in issue
                   for issue in builder.last_build_issues)
    assert (f"{mat}.outColor", f"{mat}SG.rman__surface") in fake_maya.connections
    assert any(src == base_connection and dst == f"{mat}.diffuseColor"
               for src, dst in fake_maya.connections)


def test_pxr_surface_metallic_model_defaults_missing_metallic_to_zero(
        fake_maya, monkeypatch):
    builder, log = _make_builder()
    captured = {}

    def fake_apply_metallic(mat_config, m_node, inputs, logger):
        captured["inputs"] = inputs
        return {"baseColor", "metallic"}, []

    monkeypatch.setattr(
        material_builder_module, "apply_metallic", fake_apply_metallic)

    builder.build(
        "PxrSurface", "hero",
        {"baseColor": "C:/tex/color.png"},
        use_qss=False, use_full_chain=False,
    )

    assert captured["inputs"]["metallic"] == {"value": 0, "connection": None}
    assert captured["inputs"]["baseColor"]["connection"].endswith(".outColor")
    assert len([node_type for node_type, _node, _kwargs in fake_maya.created
                if node_type == "file"]) == 1
    assert builder.last_build_issues == []


def test_pxr_surface_metallic_model_reports_unconsumed_texture(
        fake_maya, monkeypatch):
    builder, log = _make_builder()

    def fake_apply_metallic(mat_config, m_node, inputs, logger):
        return {"baseColor"}, []

    monkeypatch.setattr(
        material_builder_module, "apply_metallic", fake_apply_metallic)

    builder.build(
        "PxrSurface", "hero",
        {"baseColor": "C:/tex/color.png", "metallic": "C:/tex/metal.png"},
        use_qss=False, use_full_chain=False,
    )

    assert any("metallic: input texture not consumed by metallic model" in issue
               for issue in builder.last_build_issues)
    assert not any("no target attribute mapping" in issue
                   for issue in builder.last_build_issues)
    assert not any(dst.startswith("tex_") and dst.endswith(".diffuseGain")
                   for src, dst in fake_maya.connections)


def test_pxr_surface_metallic_model_with_real_helper_configures_material(
        fake_maya):
    builder, log = _make_builder()

    mat = builder.build(
        "PxrSurface", "hero",
        {"baseColor": "C:/tex/color.png"},
        use_qss=False, use_full_chain=False,
    )

    set_values = {plug: args for plug, args, kwargs in fake_maya.set_attrs}
    assert set_values[f"{mat}.specularFresnelMode"] == (0,)
    assert set_values[f"{mat}.specularModelType"] == (1,)
    assert set_values[f"{mat}.specularEnergyCompensation"] == (1,)
    assert set_values[f"{mat}.specularEdgeColor"] == (1.0, 1.0, 1.0)
    assert set_values[f"{mat}.specularFresnelShape"] == (4.2,)
    assert set_values[f"{mat}.specularFaceColor"] == (0.04, 0.04, 0.04)
    assert set_values[f"{mat}.diffuseGain"] == (1.0,)
    assert any(dst == f"{mat}.diffuseColor" and src.endswith(".outColor")
               for src, dst in fake_maya.connections)
    assert any("constant metallic approximation" in issue
               for issue in builder.last_build_issues)


def test_batch_builder_build_all_runs_inside_texture_stats_scope(
        fake_maya, monkeypatch):
    log = Logger()
    ctx = BuilderContext(logger=log, config_loader=ConfigLoader())
    bb = BatchBuilder(ctx, logger=log)
    observed = []
    original = bb._build_one_safe

    def wrapped(*args, **kwargs):
        observed.append(texture_stats._cache.get())
        return original(*args, **kwargs)

    monkeypatch.setattr(bb, "_build_one_safe", wrapped)
    token = texture_stats._cache.set(None)
    try:
        results = bb.build_all(
            [{"name": "hero", "channels": {}}], "aiStandardSurface",
            use_qss=False, use_full_chain=False,
        )
        assert observed == [{}]
        assert texture_stats._cache.get() is None
    finally:
        texture_stats._cache.reset(token)
    assert len(results) == 1 and results[0].built
