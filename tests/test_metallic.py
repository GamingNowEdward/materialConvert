import pytest

from material_convert.core.config.loader import MaterialConfig
from material_convert.core.logger import LogLevel, Logger
from material_convert.core.scene import metallic as metallic_module


MODEL = {
    "mode_attr": "modeAttr", "mode_value": 0,
    "model_attr": "modelAttr", "model_value": 1,
    "energy_attr": "energyAttr", "energy_value": 1,
    "face": "faceAttr", "edge": "edgeAttr", "exponent": "exponentAttr",
    "f0": 0.04, "dielectric_power": 4.2, "metal_power": 3.15,
    "mixed_power": 4.5, "split": 0.8,
}


class FakeCmds:
    def __init__(self):
        self.attrs = {}
        self.connections = {}
        self.set_calls = []
        self.connect_calls = []
        self.get_calls = []

    def setAttr(self, plug, *values):
        self.set_calls.append((plug, values))
        value = values[0] if len(values) == 1 else tuple(values)
        self.attrs[plug] = value

    def connectAttr(self, source_plug, target_plug, force=False):
        self.connect_calls.append((source_plug, target_plug, force))
        self.connections[target_plug] = source_plug

    def getAttr(self, plug):
        self.get_calls.append(plug)
        if plug not in self.attrs:
            raise RuntimeError("missing attribute " + plug)
        return self.attrs[plug]

    def listConnections(self, plug, source=True, destination=False, plugs=True):
        if plug in self.connections:
            return [self.connections[plug]]
        return []

    def createNode(self, *args, **kwargs):
        raise AssertionError("metallic must not create nodes")

    def shadingNode(self, *args, **kwargs):
        raise AssertionError("metallic must not create nodes")


@pytest.fixture
def fake_cmds(monkeypatch):
    fake = FakeCmds()
    monkeypatch.setattr(metallic_module, "cmds", fake)
    return fake


@pytest.mark.parametrize("operation", ["setAttr", "connectAttr"])
def test_failed_native_write_aborts_before_commit(fake_cmds, monkeypatch, operation):
    def locked(*args, **kwargs):
        raise RuntimeError("locked plug")

    monkeypatch.setattr(fake_cmds, operation, locked)
    inputs = {"metallic": {"value": 1}, "baseColor": {"connection": "texture.outColor"}}
    with pytest.raises(RuntimeError, match="locked plug"):
        metallic_module.apply_metallic(_config(_model()), "target", inputs, Logger())


@pytest.fixture
def stats_table(monkeypatch):
    table = {}

    def fake_read_texture_stats(plug):
        entry = table.get(plug)
        if entry is None:
            raise ValueError("no texture statistics for " + plug)
        if isinstance(entry, Exception):
            raise entry
        return dict(entry)

    monkeypatch.setattr(metallic_module, "read_texture_stats",
                        fake_read_texture_stats)
    return table


def _model(**overrides):
    model = dict(MODEL)
    model.update(overrides)
    return model


def _config(model=None, logger=None):
    material = {
        "node_type": "TestSurface",
        "renderer": "test",
        "short_name": "ts",
        "uiPanel_display_name": "Test Surface",
    }
    if model is not None:
        material["metallic_model"] = model
    raw = {
        "material": material,
        "base": {"baseColor": "diffuseColor", "baseColorWeight": "diffuseGain"},
    }
    return MaterialConfig(raw, "test.json", logger=logger or Logger())


def _inputs(m=None, base=None, weight=None, metallic=None):
    result = {}
    if metallic is not None:
        result["metallic"] = metallic
    if base is not None:
        result["baseColor"] = base
    if weight is not None:
        result["baseColorWeight"] = weight
    return result


def _warn_messages(log):
    return [record.message for record in log.poll(0)
            if record.level == LogLevel.WARN]


def _native_material(fake, material, model, exponent, face_value=None,
                     face_conn=None, mode=None, model_value=None, energy=None,
                     edge=(1.0, 1.0, 1.0)):
    fake.attrs[f"{material}.{model['mode_attr']}"] = (
        model["mode_value"] if mode is None else mode)
    fake.attrs[f"{material}.{model['model_attr']}"] = (
        model["model_value"] if model_value is None else model_value)
    fake.attrs[f"{material}.{model['energy_attr']}"] = (
        model["energy_value"] if energy is None else energy)
    fake.attrs[f"{material}.{model['edge']}"] = edge
    fake.attrs[f"{material}.{model['exponent']}"] = exponent
    face_plug = f"{material}.{model['face']}"
    if face_conn:
        fake.connections[face_plug] = face_conn
    else:
        fake.attrs[face_plug] = face_value


def _roundtrip_inputs(fake, material, config):
    base_attr = config.get_maya_attr("baseColor")
    weight_attr = config.get_maya_attr("baseColorWeight")
    base_plug = f"{material}.{base_attr}"
    weight_plug = f"{material}.{weight_attr}"
    base_conn = fake.connections.get(base_plug)
    weight_conn = fake.connections.get(weight_plug)
    return {
        "baseColor": {
            "value": None if base_conn else fake.attrs.get(base_plug),
            "connection": base_conn,
        },
        "baseColorWeight": {
            "value": None if weight_conn else fake.attrs.get(weight_plug),
            "connection": weight_conn,
        },
    }


def test_apply_noop_without_model_or_metallic_input(fake_cmds, stats_table):
    log = Logger()
    consumed, issues = metallic_module.apply_metallic(
        _config(model=None), "target", _inputs(
            metallic={"value": 0.5, "connection": None},
            base={"value": (0.4, 0.2, 0.1), "connection": None},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == set()
    assert issues == []
    consumed, issues = metallic_module.apply_metallic(
        _config(model=_model()), "target", _inputs(
            base={"value": (0.4, 0.2, 0.1), "connection": None},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == set()
    assert issues == []
    assert fake_cmds.set_calls == []
    assert fake_cmds.connect_calls == []


def test_apply_constant_metallic_formula(fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 0.5, "connection": None},
            base={"value": (0.4, 0.2, 0.1), "connection": None},
            weight={"value": 0.8, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert issues
    assert _warn_messages(log)
    assert fake_cmds.attrs["target.modeAttr"] == 0
    assert fake_cmds.attrs["target.modelAttr"] == 1
    assert fake_cmds.attrs["target.energyAttr"] == 1
    assert fake_cmds.attrs["target.edgeAttr"] == (1.0, 1.0, 1.0)
    assert fake_cmds.attrs["target.diffuseColor"] == pytest.approx((0.4, 0.2, 0.1))
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(0.4)
    assert fake_cmds.attrs["target.faceAttr"] == pytest.approx((0.22, 0.12, 0.07))
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(3.675)
    assert all(plug.startswith("target.") for plug, _ in fake_cmds.set_calls)
    assert fake_cmds.connect_calls == []


def test_apply_constant_endpoints_and_config_driven_values(fake_cmds, stats_table):
    log = Logger()
    model = _model(
        mode_attr="mAttr", mode_value=7, model_attr="gAttr", model_value=3,
        energy_attr="eAttr", energy_value=0.5, face="fAttr", edge="wAttr",
        exponent="pAttr", f0=0.05, dielectric_power=5.0, metal_power=2.0,
        mixed_power=6.0, split=0.7)
    config = _config(model=model, logger=log)
    for m, expected_p, expected_face, expected_gain in (
            (0.0, 5.0, (0.05, 0.05, 0.05), 0.8),
            (0.25, 4.25, (0.0875, 0.1375, 0.1875), 0.6),
            (1.0, 2.0, (0.2, 0.4, 0.6), 0.0)):
        fake_cmds.attrs.clear()
        fake_cmds.set_calls.clear()
        consumed, issues = metallic_module.apply_metallic(
            config, "target", _inputs(
                metallic={"value": m, "connection": None},
                base={"value": (0.2, 0.4, 0.6), "connection": None},
                weight={"value": 0.8, "connection": None}), log)
        assert consumed == {"metallic", "baseColor", "baseColorWeight"}
        assert issues
        assert fake_cmds.attrs["target.mAttr"] == 7
        assert fake_cmds.attrs["target.gAttr"] == 3
        assert fake_cmds.attrs["target.eAttr"] == pytest.approx(0.5)
        assert fake_cmds.attrs["target.wAttr"] == (1.0, 1.0, 1.0)
        assert fake_cmds.attrs["target.fAttr"] == pytest.approx(expected_face)
        assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(expected_gain)
        assert fake_cmds.attrs["target.pAttr"] == pytest.approx(expected_p)


def test_apply_constant_metallic_with_texture_base(fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["color.outColor"] = {
        "mean": (0.2, 0.1, 0.05), "scalar": 0.2,
        "inverse": "color.outTransparencyR"}

    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 0.0, "connection": None},
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.connections["target.diffuseColor"] == "color.outColor"
    assert "target.faceAttr" not in fake_cmds.connections
    assert fake_cmds.attrs["target.faceAttr"] == pytest.approx((0.04, 0.04, 0.04))
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(4.2)
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(1.0)
    assert issues

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    fake_cmds.set_calls.clear()
    fake_cmds.connect_calls.clear()
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 1.0, "connection": None},
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    assert fake_cmds.connections["target.diffuseColor"] == "color.outColor"
    assert fake_cmds.connections["target.faceAttr"] == "color.outColor"
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(3.15)
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(0.0)
    assert issues

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    fake_cmds.set_calls.clear()
    fake_cmds.connect_calls.clear()
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 0.5, "connection": None},
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    assert fake_cmds.connections["target.diffuseColor"] == "color.outColor"
    assert "target.faceAttr" not in fake_cmds.connections
    assert fake_cmds.attrs["target.faceAttr"] == pytest.approx((0.12, 0.07, 0.045))
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(3.675)
    assert any("linear mean" in issue for issue in issues)
    assert any("local reflection texture is lost" in issue for issue in issues)


def test_apply_constant_metallic_texture_mean_unreadable_falls_back(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["color.outColor"] = ValueError("packed RGBA")
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 0.5, "connection": None},
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.connections["target.diffuseColor"] == "color.outColor"
    assert fake_cmds.attrs["target.faceAttr"] == pytest.approx((0.04, 0.04, 0.04))
    assert any("edge" not in issue for issue in issues)
    assert any("baseColor linear mean unavailable" in issue for issue in issues)
    assert _warn_messages(log)


def test_apply_constant_metallic_weight_connection(fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["weight.outColorR"] = {
        "mean": (0.8, 0.8, 0.8), "scalar": 0.8, "inverse": None}
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 0.0, "connection": None},
            base={"value": (0.2, 0.1, 0.05), "connection": None},
            weight={"value": None, "connection": "weight.outColorR"}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.connections["target.diffuseGain"] == "weight.outColorR"
    assert issues

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    fake_cmds.set_calls.clear()
    fake_cmds.connect_calls.clear()
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 0.5, "connection": None},
            base={"value": (0.2, 0.1, 0.05), "connection": None},
            weight={"value": None, "connection": "weight.outColorR"}), log)
    assert fake_cmds.connections.get("target.diffuseGain") is None
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(0.4)
    assert any("connected baseColorWeight approximated" in issue
               for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    fake_cmds.set_calls.clear()
    fake_cmds.connect_calls.clear()
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 1.0, "connection": None},
            base={"value": (0.2, 0.1, 0.05), "connection": None},
            weight={"value": None, "connection": "weight.outColorR"}), log)
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(0.0)
    assert any("connection dropped" in issue for issue in issues)


def test_apply_texture_metallic_verified_inverse_direct(fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["metal.outColorR"] = {
        "mean": (0.95, 0.95, 0.95), "scalar": 0.95,
        "inverse": "metal.outTransparencyR"}
    stats_table["base.outColor"] = {
        "mean": (0.3, 0.2, 0.1), "scalar": 0.3, "inverse": None}
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": None, "connection": "metal.outColorR"},
            base={"value": None, "connection": "base.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.connections["target.diffuseColor"] == "base.outColor"
    assert fake_cmds.connections["target.faceAttr"] == "base.outColor"
    assert fake_cmds.connections["target.diffuseGain"] == "metal.outTransparencyR"
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(3.15)
    assert fake_cmds.attrs["target.modeAttr"] == 0
    assert fake_cmds.attrs["target.modelAttr"] == 1
    assert fake_cmds.attrs["target.energyAttr"] == 1
    assert fake_cmds.attrs["target.edgeAttr"] == (1.0, 1.0, 1.0)
    assert issues
    assert any("direct texture approximation" in issue for issue in issues)
    assert any("low metalness texture mean" in issue for issue in issues) is False
    assert all(plug.startswith("target.") for plug, _ in fake_cmds.set_calls)


def test_apply_texture_metallic_low_mean_uses_conservative_mixed_power(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["metal.outColorR"] = {
        "mean": (0.55, 0.55, 0.55), "scalar": 0.55,
        "inverse": "metal.outTransparencyR"}
    stats_table["base.outColor"] = {
        "mean": (0.3, 0.2, 0.1), "scalar": 0.3, "inverse": None}
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": None, "connection": "metal.outColorR"},
            base={"value": None, "connection": "base.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.connections["target.diffuseGain"] == "metal.outTransparencyR"
    assert fake_cmds.connections["target.faceAttr"] == "base.outColor"
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(4.5)
    assert any("low metalness texture mean" in issue for issue in issues)
    assert any("conservative mixed exponent" in issue for issue in issues)


def test_apply_texture_metallic_without_inverse_does_not_connect_transparency(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["metal.outColorR"] = {
        "mean": (0.6, 0.6, 0.6), "scalar": 0.6, "inverse": None}
    stats_table["base.outColor"] = {
        "mean": (0.2, 0.1, 0.05), "scalar": 0.2, "inverse": None}
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": None, "connection": "metal.outColorR"},
            base={"value": None, "connection": "base.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.connections["target.diffuseColor"] == "base.outColor"
    assert "target.diffuseGain" not in fake_cmds.connections
    assert "target.faceAttr" not in fake_cmds.connections
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(0.4)
    assert fake_cmds.attrs["target.faceAttr"] == pytest.approx(
        (0.04 * 0.4 + 0.2 * 0.6, 0.04 * 0.4 + 0.1 * 0.6,
         0.04 * 0.4 + 0.05 * 0.6))
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(4.2 - 1.05 * 0.6)
    assert not any("Transparency" in dst for _, dst, _ in fake_cmds.connect_calls)
    assert any("no verified inverse transparency" in issue for issue in issues)
    assert any("outTransparency is not used" in issue for issue in issues)
    assert any("low metalness fallback" in issue for issue in issues)


def test_apply_texture_metallic_unreadable_uses_conservative_dielectric_fallback(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["metal.outColorR"] = ValueError("packed RGBA PNG")
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": None, "connection": "metal.outColorR"},
            base={"value": (0.3, 0.2, 0.1), "connection": None},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.attrs["target.diffuseColor"] == pytest.approx((0.3, 0.2, 0.1))
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(1.0)
    assert fake_cmds.attrs["target.faceAttr"] == pytest.approx((0.04, 0.04, 0.04))
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(4.2)
    assert fake_cmds.connect_calls == []
    assert any("conservative low metalness dielectric fallback" in issue
               for issue in issues)
    assert any("low metalness fallback" in issue for issue in issues)
    assert _warn_messages(log)


def test_apply_texture_metallic_inverse_with_nonunit_weight_avoids_inverse(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["metal.outColorR"] = {
        "mean": (0.95, 0.95, 0.95), "scalar": 0.95,
        "inverse": "metal.outTransparencyR"}
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": None, "connection": "metal.outColorR"},
            base={"value": (0.3, 0.2, 0.1), "connection": None},
            weight={"value": 0.5, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert "target.diffuseGain" not in fake_cmds.connections
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(0.5 * 0.05)
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(4.2 - 1.05 * 0.95)
    assert any("baseColorWeight is not a constant 1" in issue for issue in issues)


def test_reverse_constant_family_recovers_values(fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    _native_material(fake_cmds, "source", MODEL, exponent=3.675,
                     face_value=(0.22, 0.12, 0.07))
    inputs = _inputs(
        base={"value": (0.4, 0.2, 0.1), "connection": None},
        weight={"value": 0.4, "connection": None})
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, log)
    assert overrides["metallic"] == {"value": pytest.approx(0.5), "connection": None}
    assert overrides["baseColor"]["value"] == pytest.approx((0.4, 0.2, 0.1))
    assert overrides["baseColor"]["connection"] is None
    assert overrides["baseColorWeight"] == {
        "value": pytest.approx(0.8), "connection": None}
    assert issues
    assert any("reverse inference matched constant parameter family" in issue
               for issue in issues)
    assert _warn_messages(log)
    assert fake_cmds.set_calls == []
    assert fake_cmds.connect_calls == []


def test_reverse_constant_family_degenerate_face_and_unrecoverable_weight(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    _native_material(fake_cmds, "source", MODEL, exponent=4.2,
                     face_value=(0.04, 0.04, 0.04))
    inputs = _inputs(
        base={"value": (0.04, 0.04, 0.04), "connection": None},
        weight={"value": 1.0, "connection": None})
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, log)
    assert overrides["metallic"]["value"] == pytest.approx(0.0)
    assert overrides["baseColorWeight"]["value"] == pytest.approx(1.0)
    assert any("near f0" in issue for issue in issues)
    assert any("no independent metallic evidence" in issue for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.15,
                     face_value=(0.8, 0.5, 0.1))
    inputs = _inputs(
        base={"value": (0.8, 0.5, 0.1), "connection": None},
        weight={"value": 0.0, "connection": None})
    log2 = Logger()
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, log2)
    assert overrides["metallic"]["value"] == pytest.approx(1.0)
    assert overrides["baseColorWeight"]["value"] == pytest.approx(1.0)
    assert any("unobservable at m=1" in issue for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.675,
                     face_value=(0.22, 0.12, 0.07))
    inputs = _inputs(
        base={"value": (0.4, 0.2, 0.1), "connection": None},
        weight={"value": 0.0, "connection": None})
    log3 = Logger()
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, log3)
    assert overrides["metallic"]["value"] == pytest.approx(0.5)
    assert overrides["baseColorWeight"]["value"] == pytest.approx(0.0)
    assert any("zero gain alone is not evidence of m=1" in issue
               for issue in issues)


def test_reverse_constant_family_rejects_non_family_materials(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    base_inputs = _inputs(
        base={"value": (0.4, 0.2, 0.1), "connection": None},
        weight={"value": 0.4, "connection": None})

    def check(exponent=3.675, face_value=(0.22, 0.12, 0.07), **kwargs):
        fake_cmds.attrs.clear()
        fake_cmds.connections.clear()
        _native_material(fake_cmds, "source", MODEL, exponent=exponent,
                         face_value=face_value, **kwargs)
        test_log = Logger()
        overrides, issues = metallic_module.extract_metallic(
            config, "source", base_inputs, test_log)
        assert overrides == {}
        assert issues
        assert _warn_messages(test_log)
        assert fake_cmds.set_calls == []
        assert fake_cmds.connect_calls == []

    check(mode=1)
    check(edge=(0.5, 0.5, 0.5))
    check(exponent=5.0)
    check(face_value=(0.25, 0.12, 0.07))
    check(face_value=(0.22, 0.12, 0.07), model_value=0)
    check(face_value=(0.22, 0.12, 0.07), energy=0.0)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.15,
                     face_value=(0.8, 0.5, 0.1))
    fake_cmds.attrs["source.exponentAttr"] = 3.15
    fake_cmds.connections["source.exponentAttr"] = "driver.outColorX"
    overrides, issues = metallic_module.extract_metallic(
        config, "source", base_inputs, Logger())
    assert overrides == {}
    assert any("must be constant" in issue for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.675,
                     face_value=(0.22, 0.12, 0.07))
    bad_weight_log = Logger()
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": (0.4, 0.2, 0.1), "connection": None},
            weight={"value": None, "connection": "gain.outColor"}), bad_weight_log)
    assert overrides == {}
    assert any("rejected" in issue for issue in issues)
    assert _warn_messages(bad_weight_log)


def test_reverse_constant_metallic_with_base_texture(fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    stats_table["color.outColor"] = {
        "mean": (0.2, 0.1, 0.05), "scalar": 0.2,
        "inverse": "color.outTransparencyR"}

    _native_material(fake_cmds, "source", MODEL, exponent=3.675,
                     face_value=(0.12, 0.07, 0.045))
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 0.5, "connection": None}), log)
    assert overrides["metallic"]["value"] == pytest.approx(0.5)
    assert overrides["baseColor"] == {"value": None, "connection": "color.outColor"}
    assert overrides["baseColorWeight"]["value"] == pytest.approx(1.0)
    assert any("linear base mean" in issue for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.15,
                     face_conn="color.outColor")
    stats_table["color.outColor"] = ValueError("bad texture")
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 0.0, "connection": None}), Logger())
    assert overrides["metallic"]["value"] == pytest.approx(1.0)
    assert overrides["baseColor"] == {"value": None, "connection": "color.outColor"}
    assert any("unobservable at m=1" in issue for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.675,
                     face_value=(0.04, 0.04, 0.04))
    stats_table["color.outColor"] = {
        "mean": (0.2, 0.1, 0.05), "scalar": 0.2, "inverse": None}
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 0.5, "connection": None}), Logger())
    assert overrides == {}
    assert any("does not match" in issue for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.675,
                     face_conn="color.outColor")
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 0.5, "connection": None}), Logger())
    assert overrides == {}
    assert any("directly reuses the baseColor texture" in issue
               for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.675,
                     face_value=(0.12, 0.07, 0.045))
    stats_table["color.outColor"] = ValueError("unreadable png")
    unreadable_log = Logger()
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": None, "connection": "color.outColor"},
            weight={"value": 0.5, "connection": None}), unreadable_log)
    assert overrides == {}
    assert any("texture statistics are unavailable" in issue for issue in issues)
    assert _warn_messages(unreadable_log)


def test_reverse_texture_metallic_recovers_canonical_connection_and_warns(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    _native_material(fake_cmds, "source", MODEL, exponent=4.5,
                     face_conn="color.outColor")
    stats_table["metal.outColorR"] = {
        "mean": (0.55, 0.55, 0.55), "scalar": 0.55,
        "inverse": "metal.outTransparencyR"}
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": None, "connection": "color.outColor"},
            weight={"value": None, "connection": "metal.outTransparencyR"}), log)
    assert overrides["metallic"] == {
        "value": None, "connection": "metal.outColorR"}
    assert overrides["baseColor"] == {
        "value": None, "connection": "color.outColor"}
    assert overrides["baseColorWeight"]["value"] == pytest.approx(1.0)
    assert any("cannot be uniquely recovered" in issue for issue in issues)
    assert any("hand-built material matching the same graph" in issue
               for issue in issues)
    assert any("do not modify the shared file" in issue for issue in issues)
    assert _warn_messages(log)
    assert fake_cmds.set_calls == []
    assert fake_cmds.connect_calls == []

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    _native_material(fake_cmds, "source", MODEL, exponent=3.15,
                     face_conn="color.outColor")
    stats_table["metal.outColorR"] = {
        "mean": (0.95, 0.95, 0.95), "scalar": 0.95,
        "inverse": "metal.outTransparencyR"}
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": None, "connection": "color.outColor"},
            weight={"value": None, "connection": "metal.outTransparencyR"}),
        Logger())
    assert overrides["metallic"]["connection"] == "metal.outColorR"
    assert issues


def test_reverse_texture_metallic_rejects_unverified_or_mismatched_cases(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    _native_material(fake_cmds, "source", MODEL, exponent=4.5,
                     face_conn="color.outColor")
    inputs = _inputs(
        base={"value": None, "connection": "color.outColor"},
        weight={"value": None, "connection": "metal.outTransparencyR"})

    stats_table["metal.outColorR"] = {
        "mean": (0.55, 0.55, 0.55), "scalar": 0.55, "inverse": None}
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, Logger())
    assert overrides == {}
    assert any("not a verified inverse transparency plug" in issue
               for issue in issues)

    stats_table["metal.outColorR"] = {
        "mean": (0.55, 0.55, 0.55), "scalar": 0.55,
        "inverse": "metal.outTransparencyR"}
    _native_material(fake_cmds, "source", MODEL, exponent=4.2,
                     face_conn="color.outColor")
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, Logger())
    assert overrides == {}
    assert any("does not match texture mean branch" in issue for issue in issues)

    _native_material(fake_cmds, "source", MODEL, exponent=4.5,
                     face_conn="other.outColor")
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, Logger())
    assert overrides == {}
    assert any("does not match baseColor connection" in issue for issue in issues)

    stats_table["metal.outColorR"] = ValueError("cannot decode")
    _native_material(fake_cmds, "source", MODEL, exponent=4.5,
                     face_conn="color.outColor")
    failed_log = Logger()
    overrides, issues = metallic_module.extract_metallic(
        config, "source", inputs, failed_log)
    assert overrides == {}
    assert any("could not be verified" in issue for issue in issues)
    assert _warn_messages(failed_log)


def test_apply_clamps_out_of_range_metallic_and_reports_invalid_value(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 1.4, "connection": None},
            base={"value": (0.4, 0.2, 0.1), "connection": None},
            weight={"value": 1.0, "connection": None}), log)
    assert consumed == {"metallic", "baseColor", "baseColorWeight"}
    assert fake_cmds.attrs["target.exponentAttr"] == pytest.approx(3.15)
    assert fake_cmds.attrs["target.diffuseGain"] == pytest.approx(0.0)
    assert any("outside [0,1]" in issue for issue in issues)
    assert any("unobservable in the target" in issue for issue in issues)

    fake_cmds.attrs.clear()
    fake_cmds.set_calls.clear()
    bad_log = Logger()
    consumed, issues = metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": "bad", "connection": None},
            base={"value": (0.4, 0.2, 0.1), "connection": None},
            weight={"value": 1.0, "connection": None}), bad_log)
    assert consumed == set()
    assert issues
    assert fake_cmds.set_calls == []
    assert _warn_messages(bad_log)


def test_reverse_near_one_warns_about_ill_conditioned_weight(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    p = 4.2 + (3.15 - 4.2) * 0.997
    face = tuple(0.04 * 0.003 + channel * 0.997
                 for channel in (0.8, 0.5, 0.1))
    _native_material(fake_cmds, "source", MODEL, exponent=p, face_value=face)
    weight_gain = 0.5 * 0.003
    overrides, issues = metallic_module.extract_metallic(
        config, "source", _inputs(
            base={"value": (0.8, 0.5, 0.1), "connection": None},
            weight={"value": weight_gain, "connection": None}), log)
    assert overrides["metallic"]["value"] == pytest.approx(0.997)
    assert overrides["baseColorWeight"]["value"] == pytest.approx(0.5)
    assert any("close to 1" in issue for issue in issues)
    assert any("ill-conditioned" in issue for issue in issues)


def test_forward_then_reverse_roundtrip_constant_and_texture(
        fake_cmds, stats_table):
    log = Logger()
    config = _config(model=_model(), logger=log)
    metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": 0.5, "connection": None},
            base={"value": (0.4, 0.2, 0.1), "connection": None},
            weight={"value": 0.8, "connection": None}), log)
    inputs = _roundtrip_inputs(fake_cmds, "target", config)
    overrides, issues = metallic_module.extract_metallic(
        config, "target", inputs, log)
    assert overrides["metallic"]["value"] == pytest.approx(0.5)
    assert overrides["baseColor"]["value"] == pytest.approx((0.4, 0.2, 0.1))
    assert overrides["baseColorWeight"]["value"] == pytest.approx(0.8)
    assert issues

    fake_cmds.attrs.clear()
    fake_cmds.connections.clear()
    fake_cmds.set_calls.clear()
    fake_cmds.connect_calls.clear()
    stats_table["metal.outColorR"] = {
        "mean": (0.95, 0.95, 0.95), "scalar": 0.95,
        "inverse": "metal.outTransparencyR"}
    stats_table["base.outColor"] = {
        "mean": (0.3, 0.2, 0.1), "scalar": 0.3, "inverse": None}
    metallic_module.apply_metallic(
        config, "target", _inputs(
            metallic={"value": None, "connection": "metal.outColorR"},
            base={"value": None, "connection": "base.outColor"},
            weight={"value": 1.0, "connection": None}), log)
    inputs = _roundtrip_inputs(fake_cmds, "target", config)
    overrides, issues = metallic_module.extract_metallic(
        config, "target", inputs, log)
    assert overrides["metallic"] == {
        "value": None, "connection": "metal.outColorR"}
    assert overrides["baseColor"] == {
        "value": None, "connection": "base.outColor"}
    assert overrides["baseColorWeight"]["value"] == pytest.approx(1.0)
    assert any("cannot be uniquely recovered" in issue for issue in issues)
