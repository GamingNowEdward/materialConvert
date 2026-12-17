import pytest

from material_convert.core.logger import LogLevel, Logger
import material_convert.core.scene.node_utils as node_utils


def test_smart_connect_direct(monkeypatch):
    log = Logger()
    calls = []
    monkeypatch.setattr(node_utils.cmds, "isConnected", lambda a, b: False)
    monkeypatch.setattr(node_utils.cmds, "connectAttr",
                        lambda a, b, force=True: calls.append((a, b)))
    assert node_utils.smart_connect("file1.outColor", "mat1.baseColor", logger=log) is True
    assert calls == [("file1.outColor", "mat1.baseColor")]


def test_smart_connect_already_connected(monkeypatch):
    monkeypatch.setattr(node_utils.cmds, "isConnected", lambda a, b: True)
    assert node_utils.smart_connect("a.out", "b.in", logger=Logger()) is True


def test_smart_connect_outcolor_fallback(monkeypatch):
    calls = []
    state = {"n": 0}

    def connect_attr(a, b, force=True):
        state["n"] += 1
        if state["n"] == 1:
            raise RuntimeError("type mismatch")
        calls.append((a, b))

    monkeypatch.setattr(node_utils.cmds, "isConnected", lambda a, b: False)
    monkeypatch.setattr(node_utils.cmds, "connectAttr", connect_attr)
    assert node_utils.smart_connect("file1.outAlpha", "mat1.diffuseColor",
                                    logger=Logger()) is True
    assert calls == [("file1.outColor", "mat1.diffuseColor")]


def test_smart_connect_outalpha_fallback(monkeypatch):
    calls = []
    state = {"n": 0}

    def connect_attr(a, b, force=True):
        state["n"] += 1
        if state["n"] in (1, 2):
            raise RuntimeError("fail")
        calls.append((a, b))

    monkeypatch.setattr(node_utils.cmds, "isConnected", lambda a, b: False)
    monkeypatch.setattr(node_utils.cmds, "connectAttr", connect_attr)
    assert node_utils.smart_connect("file1.outAlpha", "mat1.diffuse",
                                    logger=Logger()) is True
    assert calls == [("file1.outAlpha", "mat1.diffuse")]


def test_smart_connect_all_fail(monkeypatch):
    log = Logger()
    monkeypatch.setattr(node_utils.cmds, "isConnected", lambda a, b: False)

    def boom(a, b, force=True):
        raise RuntimeError("boom")

    monkeypatch.setattr(node_utils.cmds, "connectAttr", boom)
    assert node_utils.smart_connect("file1.outColor", "mat1.baseColor", logger=log) is False
    warns = [r for r in log.poll(0) if r.level == LogLevel.WARN]
    assert len(warns) == 1
    assert "boom" in warns[0].message


def test_smart_connect_empty_plug():
    log = Logger()
    assert node_utils.smart_connect("", "b.in", logger=log) is False
    assert node_utils.smart_connect("a.out", None, logger=log) is False
    warns = [r for r in log.poll(0) if r.level == LogLevel.WARN]
    assert len(warns) == 2


def test_raw_cc_access_helpers(monkeypatch):
    calls = []
    values = {"cc1.level": 2.0}

    monkeypatch.setattr(node_utils.cmds, "objExists",
                        lambda plug: plug in values)
    monkeypatch.setattr(node_utils.cmds, "getAttr",
                        lambda plug: values[plug])
    monkeypatch.setattr(node_utils.cmds, "listConnections",
                        lambda plug, **kwargs: ["tex1.outColor"]
                        if plug == "cc1.input" else [])
    monkeypatch.setattr(node_utils.cmds, "setAttr",
                        lambda plug, *args: calls.append((plug, args)))

    assert node_utils.cc_attribute_exists("cc1", "level") is True
    assert node_utils.cc_attribute_exists("cc1", "missing") is False
    assert node_utils.read_cc_raw_attr("cc1", "level") == 2.0
    assert node_utils.is_cc_attr_driven("cc1", "input") is True
    assert node_utils.is_cc_attr_driven("cc1", "level") is False
    node_utils.set_cc_raw_attr("cc1", "level", 3.0)
    node_utils.set_cc_raw_attr("cc1", "rgb", (0.1, 0.2, 0.3))
    assert calls == [("cc1.level", (3.0,)),
                     ("cc1.rgb", (0.1, 0.2, 0.3))]
    assert node_utils.get_cc_input_plug("cc1", "input") == "tex1.outColor"
    assert node_utils.get_cc_input_plug("cc1", "level") is None
    assert node_utils.get_cc_input_plug("cc1", "") is None


def test_get_cc_input_plug_queries_incoming_only(monkeypatch):
    calls = []

    def list_connections(plug, **kwargs):
        calls.append((plug, kwargs))
        if plug == "cc1.input" and kwargs.get("source") and kwargs.get("destination") is False:
            return ["tex1.outColor"]
        return ["downstream.mat"]

    monkeypatch.setattr(node_utils.cmds, "listConnections", list_connections)
    assert node_utils.get_cc_input_plug("cc1", "input") == "tex1.outColor"
    assert calls == [
        ("cc1.input", {"plugs": True, "source": True, "destination": False}),
    ]
