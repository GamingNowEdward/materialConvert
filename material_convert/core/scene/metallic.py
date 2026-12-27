"""Metallic approximation for configurable PBR-style surface models.

The target renderer declares its metallic model in
``material.metallic_model``.  The mapping uses only existing scene nodes and
writes only attributes on the new target material; it never creates nodes,
modifies source textures or changes shared upstream attributes.
"""

import math

import maya.cmds as cmds

from ..logger import get_logger
from . import texture_stats

_SOURCE = "metallic"

# Tolerances shared with the parameter-family forward/inverse checks.
_TOL_ATTR = 1e-4
_TOL_FACE = 2e-4
_TOL_M = 5e-4
_TOL_P = 1e-4
_M_ONE_EPS = 1e-4
_NEAR_ONE_WARN = 1e-2
_C_CH_EPS = 0.005

_PLUG_KEYS = ("mode_attr", "model_attr", "energy_attr", "face", "edge", "exponent")
_VALUE_KEYS = (
    "mode_value",
    "model_value",
    "energy_value",
    "f0",
    "split",
    "dielectric_power",
    "metal_power",
    "mixed_power",
)
_WHITE = (1.0, 1.0, 1.0)
_CONSUMED = ("metallic", "baseColor", "baseColorWeight")


def read_texture_stats(plug):
    """Resolve texture statistics through the scene helper module."""
    return texture_stats.read_texture_stats(plug)


def _log_or_default(logger):
    return logger or get_logger()


def _is_number(value):
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(float(value)))


def _as_rgb(value):
    if (isinstance(value, (list, tuple)) and len(value) == 3
            and all(_is_number(item) for item in value)):
        return tuple(float(item) for item in value)
    return None


def _rgb_diff(left, right):
    return max(abs(a - b) for a, b in zip(left, right))


def _unwrap_attr_value(value):
    if isinstance(value, list) and len(value) == 1 and isinstance(
            value[0], (tuple, list)):
        return value[0]
    return value


def _get_plug(record):
    if not isinstance(record, dict):
        return None
    connection = record.get("connection")
    if isinstance(connection, str) and connection.strip():
        return connection.strip()
    if isinstance(connection, dict):
        plug = connection.get("plug")
        if isinstance(plug, str) and plug.strip():
            return plug.strip()
    return None


def _report(issues, log, material, message, *extra_nodes):
    issues.append(message)
    nodes = tuple(node for node in ((material,) + extra_nodes) if node)
    log.warn(message, source=_SOURCE, nodes=nodes)


def _validate_model(model, issues, log, material):
    if not isinstance(model, dict) or not model:
        return False
    for key in _PLUG_KEYS:
        value = model.get(key)
        if not isinstance(value, str) or not value.strip():
            _report(issues, log, material,
                    f"metallic: metallic_model.{key} must be a native attribute name")
            return False
    for key in _VALUE_KEYS:
        if not _is_number(model.get(key)):
            _report(issues, log, material,
                    f"metallic: metallic_model.{key} must be a finite number")
            return False
    if float(model["dielectric_power"]) == float(model["metal_power"]):
        _report(issues, log, material,
                "metallic: metallic_model dielectric_power and metal_power must differ")
        return False
    return True


def _set_attr(plug, value, material, log, issues):
    try:
        if isinstance(value, (tuple, list)):
            cmds.setAttr(plug, *value)
        else:
            cmds.setAttr(plug, value)
        return True
    except Exception as exc:
        message = f"metallic: failed to set {plug}: {exc}"
        log.error(message, source=_SOURCE, nodes=(material,))
        raise RuntimeError(message) from exc


def _connect_plug(source_plug, target_plug, material, log, issues):
    if not source_plug or not target_plug:
        _report(issues, log, material,
                f"metallic: cannot connect empty plug to {target_plug}")
        return False
    try:
        # Builder and the CC transaction may already own this exact edge.
        connected = getattr(cmds, "isConnected", None)
        if callable(connected) and connected(source_plug, target_plug) is True:
            return True
        cmds.connectAttr(source_plug, target_plug, force=True)
        return True
    except Exception as exc:
        message = f"metallic: failed to connect {source_plug} -> {target_plug}: {exc}"
        log.error(message, source=_SOURCE, nodes=(material,))
        raise RuntimeError(message) from exc


def _read_stats(plug, log, material, issues, context=""):
    try:
        stats = read_texture_stats(plug)
    except Exception as exc:
        message = f"metallic: texture statistics unavailable for {plug}{context}: {exc}"
        issues.append(message)
        log.warn(message, source=_SOURCE, nodes=(material,))
        return None
    if not isinstance(stats, dict):
        _report(issues, log, material,
                f"metallic: texture statistics for {plug}{context} returned no data")
        return None
    return stats


def _apply_baseline(config, material, model, log, issues):
    _set_attr(f"{material}.{model['mode_attr']}", model["mode_value"],
              material, log, issues)
    _set_attr(f"{material}.{model['model_attr']}", model["model_value"],
              material, log, issues)
    _set_attr(f"{material}.{model['energy_attr']}", model["energy_value"],
              material, log, issues)
    _set_attr(f"{material}.{model['edge']}", _WHITE, material, log, issues)


def _base_inputs(inputs):
    record = inputs.get("baseColor")
    if not isinstance(record, dict):
        return None, None
    return _as_rgb(record.get("value")), _get_plug(record)


def _weight_input(inputs):
    record = inputs.get("baseColorWeight")
    if not isinstance(record, dict):
        return {"kind": "constant", "value": 1.0, "connection": None}
    connection = _get_plug(record)
    value = record.get("value")
    if connection:
        return {"kind": "connected", "value": None, "connection": connection}
    if value is None:
        return {"kind": "constant", "value": 1.0, "connection": None}
    if _is_number(value):
        return {"kind": "constant", "value": float(value), "connection": None}
    return {"kind": "invalid", "value": value, "connection": None}


def _gain_spec_for_constant_m(weight, m, log, material, issues):
    if weight["kind"] == "connected":
        if abs(m) <= _M_ONE_EPS:
            return ("connect", weight["connection"])
        if abs(1.0 - m) <= _M_ONE_EPS:
            _report(issues, log, material,
                    "metallic: baseColorWeight connection dropped because diffuse gain "
                    "is zero at m=1; weight is unobservable there")
            return ("set", 0.0)
        stats = _read_stats(weight["connection"], log, material, issues,
                            context=" (baseColorWeight mean)")
        if stats and _is_number(stats.get("scalar")):
            weight_mean = float(stats["scalar"])
            _report(issues, log, material,
                    f"metallic: connected baseColorWeight approximated by linear mean "
                    f"{weight_mean:.6g} before scaling by (1-m={1.0 - m:.6g}); "
                    "spatial weight variation is lost and the static estimate will not "
                    "follow texture changes")
            return ("set", weight_mean * (1.0 - m))
        _report(issues, log, material,
                "metallic: connected baseColorWeight could not be read; assuming B=1 "
                "for the diffuse gain; review the weight input")
        return ("set", 1.0 - m)
    if weight["kind"] == "invalid":
        _report(issues, log, material,
                f"metallic: invalid baseColorWeight value {weight['value']!r}; assuming B=1")
        b_value = 1.0
    else:
        b_value = weight["value"]
    return ("set", b_value * (1.0 - m))


def _face_spec_for_constant_m(model, base_val, base_conn, m, log, material, issues):
    f0 = float(model["f0"])
    if base_val is not None:
        return ("set", tuple(f0 * (1.0 - m) + channel * m for channel in base_val))
    if base_conn:
        if abs(m) <= _M_ONE_EPS:
            return ("set", (f0, f0, f0))
        if abs(1.0 - m) <= _M_ONE_EPS:
            return ("connect", base_conn)
        stats = _read_stats(base_conn, log, material, issues,
                            context=" (baseColor linear mean for specular face)")
        mean_rgb = _as_rgb(stats.get("mean")) if stats else None
        if mean_rgb is not None:
            _report(issues, log, material,
                    f"metallic: intermediate constant metallic factor m={m:.6g} with a "
                    f"connected baseColor uses its linear mean {mean_rgb} for specular "
                    "face; local reflection texture is lost and the static estimate will "
                    "not follow texture changes")
            return ("set", tuple(f0 * (1.0 - m) + mean_rgb[i] * m for i in range(3)))
        _report(issues, log, material,
                "metallic: baseColor linear mean unavailable for intermediate metallic "
                "factor; falling back to constant dielectric f0 for specular face; "
                "local reflection response is lost; review baseColor input")
        return ("set", (f0, f0, f0))
    _report(issues, log, material,
            "metallic: baseColor input is missing; assuming black for specular face "
            "and diffuse base; review baseColor input")
    return ("set", (f0, f0, f0))


def _write_mapping(config, material, model, base_spec, gain_spec, face_spec,
                   exponent, log, issues):
    _apply_baseline(config, material, model, log, issues)
    base_attr = config.get_maya_attr("baseColor")
    weight_attr = config.get_maya_attr("baseColorWeight")
    face_attr = model["face"]
    exponent_attr = model["exponent"]
    if base_attr:
        _apply_spec(f"{material}.{base_attr}", base_spec, material, log, issues,
                    "baseColor")
    else:
        _report(issues, log, material,
                "metallic: target has no baseColor mapping; diffuse base not written")
    if weight_attr:
        _apply_spec(f"{material}.{weight_attr}", gain_spec, material, log, issues,
                    "baseColorWeight")
    else:
        _report(issues, log, material,
                "metallic: target has no baseColorWeight mapping; diffuse gain not written")
    _apply_spec(f"{material}.{face_attr}", face_spec, material, log, issues,
                "metallic face")
    _set_attr(f"{material}.{exponent_attr}", float(exponent), material, log, issues)


def _apply_spec(plug, spec, material, log, issues, label):
    kind, payload = spec
    if kind == "connect":
        _connect_plug(payload, plug, material, log, issues)
    elif kind == "set":
        _set_attr(plug, payload, material, log, issues)
    else:
        _report(issues, log, material,
                f"metallic: no value available for {label}; {plug} left unchanged")


def _base_spec(base_val, base_conn):
    if base_conn:
        return ("connect", base_conn)
    if base_val is not None:
        return ("set", base_val)
    return ("none", None)


def _exponent_for_mean(model, mean_value):
    if mean_value >= float(model["split"]):
        return float(model["metal_power"])
    return float(model["mixed_power"])


def _apply_constant_metallic(config, material, model, inputs, m, log, issues):
    base_val, base_conn = _base_inputs(inputs)
    weight = _weight_input(inputs)
    base_spec = _base_spec(base_val, base_conn)
    face_spec = _face_spec_for_constant_m(model, base_val, base_conn, m,
                                          log, material, issues)
    gain_spec = _gain_spec_for_constant_m(weight, m, log, material, issues)
    dielectric = float(model["dielectric_power"])
    metal = float(model["metal_power"])
    exponent = dielectric + (metal - dielectric) * m
    _write_mapping(config, material, model, base_spec, gain_spec, face_spec,
                   exponent, log, issues)
    _report(issues, log, material,
            f"metallic: constant metallic approximation m={m:.6g}, B="
            f"{weight.get('value', 'driven')}, exponent={exponent:.6g}; Artistic "
            "Fresnel parameter mapping is an approximation; review render")
    if abs(1.0 - m) <= _M_ONE_EPS and weight["kind"] == "constant":
        _report(issues, log, material,
                "metallic: at m=1 the diffuse gain is zero and baseColorWeight B is "
                "unobservable in the target; review original B")
    return set(_CONSUMED), issues


def _apply_texture_direct(config, material, model, inputs, stats, mean_value,
                          inverse, log, issues):
    base_val, base_conn = _base_inputs(inputs)
    if base_conn:
        base_spec = ("connect", base_conn)
        face_spec = ("connect", base_conn)
    elif base_val is not None:
        base_spec = ("set", base_val)
        face_spec = ("set", base_val)
    else:
        _report(issues, log, material,
                "metallic: baseColor input is missing for direct metallic texture "
                "mapping; specular face falls back to dielectric f0 and diffuse base "
                "is left unchanged; review baseColor input")
        base_spec = ("none", None)
        face_spec = ("set", (float(model["f0"]),) * 3)
    gain_spec = ("connect", inverse)
    exponent = _exponent_for_mean(model, mean_value)
    _write_mapping(config, material, model, base_spec, gain_spec, face_spec,
                   exponent, log, issues)
    metallic_plug = _get_plug(inputs.get("metallic"))
    _report(issues, log, material,
            f"metallic: direct texture approximation uses metallic plug {metallic_plug} "
            f"(linear mean {mean_value:.6g}) with inverse plug {inverse} -> diffuseGain, "
            f"exponent={exponent:.6g} selected by split {model['split']}; baseColor is "
            "also shared into specular face instead of per-pixel f0*(1-m)+C*m, so low "
            "metalness areas over-reflect base color, local metallic/face mixing is lost, "
            "no color-space compensation is applied, and the split/exponents were fitted "
            "on limited samples; review render and do not modify shared textures")
    if mean_value < float(model["split"]):
        _report(issues, log, material,
                f"metallic: low metalness texture mean {mean_value:.6g} < split "
                f"{model['split']}; conservative mixed exponent {exponent:.6g} used; "
                "review low-metal reflection and base-color leakage")
    return set(_CONSUMED), issues


def _apply_texture_fallback(config, material, model, inputs, m, reason, log, issues):
    base_val, base_conn = _base_inputs(inputs)
    weight = _weight_input(inputs)
    base_spec = _base_spec(base_val, base_conn)
    face_spec = _face_spec_for_constant_m(model, base_val, base_conn, m,
                                          log, material, issues)
    gain_spec = _gain_spec_for_constant_m(weight, m, log, material, issues)
    dielectric = float(model["dielectric_power"])
    exponent = dielectric + (float(model["metal_power"]) - dielectric) * m
    _write_mapping(config, material, model, base_spec, gain_spec, face_spec,
                   exponent, log, issues)
    _report(issues, log, material,
            f"metallic: {reason}; falling back to constant mean m={m:.6g} with "
            f"exponent={exponent:.6g}; spatial metallic variation and local reflection "
            "response are lost and the static estimate will not follow texture changes; "
            "review metallic texture input")
    if m < float(model["split"]):
        _report(issues, log, material,
                f"metallic: low metalness fallback mean {m:.6g} < split "
                f"{model['split']}; constant exponent {exponent:.6g} used; "
                "review low-metal response")
    return set(_CONSUMED), issues


def _apply_texture_metallic(config, material, model, inputs, metallic_plug,
                            log, issues):
    stats = _read_stats(metallic_plug, log, material, issues,
                        context=" (metallic)")
    if stats is None:
        return _apply_texture_fallback(
            config, material, model, inputs, 0.0,
            f"metallic texture {metallic_plug} is unreadable; conservative low "
            "metalness dielectric fallback selected and inverse transparency is not used",
            log, issues)
    scalar = stats.get("scalar")
    if not _is_number(scalar):
        return _apply_texture_fallback(
            config, material, model, inputs, 0.0,
            f"metallic texture {metallic_plug} returned no scalar mean; conservative "
            "low metalness dielectric fallback selected and inverse transparency is not used",
            log, issues)
    mean_value = float(scalar)
    if mean_value < 0.0 or mean_value > 1.0:
        clamped = min(1.0, max(0.0, mean_value))
        _report(issues, log, material,
                f"metallic: metallic texture mean {mean_value:.6g} is outside [0,1]; "
                f"clamped to {clamped:.6g}")
        mean_value = clamped
    inverse = stats.get("inverse")
    if not isinstance(inverse, str) or not inverse.strip():
        inverse = None
    else:
        inverse = inverse.strip()
    weight = _weight_input(inputs)
    weight_is_one = (weight["kind"] == "constant"
                     and abs(weight["value"] - 1.0) <= _TOL_ATTR)
    if inverse and weight_is_one:
        return _apply_texture_direct(config, material, model, inputs, stats,
                                     mean_value, inverse, log, issues)
    if inverse and not weight_is_one:
        reason = ("inverse transparency cannot be applied because baseColorWeight is "
                  "not a constant 1")
    else:
        reason = (f"no verified inverse transparency plug for {metallic_plug}; "
                  "outTransparency is not used and shared file nodes are left untouched")
    return _apply_texture_fallback(config, material, model, inputs, mean_value,
                                   reason, log, issues)


def apply_metallic(config, material, inputs, logger=None):
    """Apply the configured metallic approximation to a target material.

    Returns ``(consumed_common_attrs, issue_strings)``.  Only existing scene
    plugs are connected and only target material attributes are set.
    """
    log = _log_or_default(logger)
    model = getattr(config, "metallic_model", None)
    if not isinstance(model, dict) or not model:
        return set(), []
    issues = []
    if not _validate_model(model, issues, log, material):
        return set(), issues
    inputs = inputs if isinstance(inputs, dict) else {}
    metallic_record = inputs.get("metallic")
    if not isinstance(metallic_record, dict):
        return set(), []
    metallic_conn = _get_plug(metallic_record)
    metallic_value = metallic_record.get("value")
    if metallic_conn is None and metallic_value is None:
        return set(), []
    if metallic_conn is not None:
        return _apply_texture_metallic(config, material, model, inputs,
                                       metallic_conn, log, issues)
    if not _is_number(metallic_value):
        _report(issues, log, material,
                f"metallic: invalid constant metallic value {metallic_value!r}; "
                "metallic mapping skipped")
        return set(), issues
    m = float(metallic_value)
    if m < 0.0 or m > 1.0:
        clamped = min(1.0, max(0.0, m))
        _report(issues, log, material,
                f"metallic: constant metallic value {m:.6g} is outside [0,1]; "
                f"clamped to {clamped:.6g}")
        m = clamped
    return _apply_constant_metallic(config, material, model, inputs, m,
                                    log, issues)


def _read_material_attr(material, attr, log, issues):
    plug = f"{material}.{attr}"
    try:
        conns = cmds.listConnections(plug, source=True, destination=False,
                                     plugs=True) or []
        if conns:
            return {"ok": True, "value": None, "connection": conns[0]}
        value = _unwrap_attr_value(cmds.getAttr(plug))
        if value is None:
            _report(issues, log, material,
                    f"metallic: could not read {plug}; reverse inference aborted")
            return {"ok": False, "value": None, "connection": None}
        return {"ok": True, "value": value, "connection": None}
    except Exception as exc:
        message = f"metallic: failed to read {plug}: {exc}; reverse inference aborted"
        issues.append(message)
        log.warn(message, source=_SOURCE, nodes=(material,))
        return {"ok": False, "value": None, "connection": None}


def _common_value(config, material, inputs, common, log, issues):
    record = inputs.get(common)
    if isinstance(record, dict):
        connection = _get_plug(record)
        value = record.get("value")
        if connection is not None or value is not None:
            return connection, value
    attr = config.get_maya_attr(common)
    if attr:
        native = _read_material_attr(material, attr, log, issues)
        if native["ok"]:
            return native["connection"], native["value"]
    return None, None


def _number_close(actual, expected, tolerance):
    return (_is_number(actual) and _is_number(expected)
            and abs(float(actual) - float(expected)) <= tolerance)


def _reject(issues, log, material, message):
    _report(issues, log, material,
            f"metallic: reverse inference rejected for {material}: {message}")
    return {}, issues


def _reject_override(issues, log, material, message):
    _reject(issues, log, material, message)
    return {}


def _infer_m_from_power(model, p):
    dielectric = float(model["dielectric_power"])
    metal = float(model["metal_power"])
    low = min(dielectric, metal)
    high = max(dielectric, metal)
    if p < low - _TOL_P or p > high + _TOL_P:
        return None
    m = (dielectric - p) / (dielectric - metal)
    if m < -_TOL_M or m > 1.0 + _TOL_M:
        return None
    if -_TOL_M < m < 0.0:
        m = 0.0
    if 1.0 < m < 1.0 + _TOL_M:
        m = 1.0
    return min(1.0, max(0.0, m))


def _check_template(model, material, native, log, issues):
    for attr_key, value_key in (
            ("mode_attr", "mode_value"),
            ("model_attr", "model_value"),
            ("energy_attr", "energy_value")):
        record = native[attr_key]
        attr = model[attr_key]
        if record["connection"]:
            return f"{attr} is connected ({record['connection']}) but must be constant"
        if not _number_close(record["value"], model[value_key], _TOL_ATTR):
            return (f"{attr}={record['value']!r} does not match expected "
                    f"{model[value_key]!r}")
    edge_record = native["edge"]
    if edge_record["connection"]:
        return f"{model['edge']} is connected but must be a constant white edge"
    edge = _as_rgb(edge_record["value"])
    if edge is None:
        return f"{model['edge']} color is unreadable"
    if _rgb_diff(edge, _WHITE) > _TOL_ATTR:
        return f"{model['edge']}={edge} is not a white edge"
    exponent_record = native["exponent"]
    if exponent_record["connection"]:
        return (f"{model['exponent']} is connected ({exponent_record['connection']}) "
                "but must be constant")
    p = exponent_record["value"]
    if not _is_number(p):
        return f"{model['exponent']} is unreadable"
    return float(p)


def _extract_texture_metallic(config, material, model, inputs, native,
                              base_conn, base_val, p, weight_conn, log, issues):
    node = weight_conn.split(".", 1)[0]
    candidate = f"{node}.outColorR"
    try:
        stats = read_texture_stats(candidate)
    except Exception as exc:
        message = (f"metallic: reverse inference rejected for {material}: connected "
                   f"baseColorWeight {weight_conn} could not be verified as an inverse "
                   f"transparency plug via {candidate}: {exc}")
        issues.append(message)
        log.warn(message, source=_SOURCE, nodes=(material,))
        return None
    if not isinstance(stats, dict) or stats.get("inverse") != weight_conn:
        _report(issues, log, material,
                f"metallic: reverse inference rejected for {material}: connected "
                f"baseColorWeight {weight_conn} is not a verified inverse transparency "
                f"plug for {candidate}; refuse to recover an unverified texture channel")
        return None
    scalar = stats.get("scalar")
    if not _is_number(scalar):
        _report(issues, log, material,
                f"metallic: reverse inference rejected for {material}: texture "
                f"statistics for {candidate} returned no scalar mean")
        return None
    scalar = min(1.0, max(0.0, float(scalar)))
    expected_p = _exponent_for_mean(model, scalar)
    if abs(p - expected_p) > _TOL_P:
        _report(issues, log, material,
                f"metallic: reverse inference rejected for {material}: exponent {p!r} "
                f"does not match texture mean branch {expected_p!r} for scalar "
                f"{scalar!r}")
        return None
    face_record = native["face"]
    face_conn = face_record["connection"]
    if base_conn:
        if face_conn != base_conn:
            _report(issues, log, material,
                    f"metallic: reverse inference rejected for {material}: specular "
                    f"face connection {face_conn!r} does not match baseColor connection "
                    f"{base_conn!r} for direct texture topology")
            return None
        base_override = {"value": None, "connection": base_conn}
        face_note = ("baseColor is shared into specular face; per-pixel "
                     "f0*(1-m)+C*m mixing remains unavailable")
    elif base_val is not None:
        if face_conn:
            _report(issues, log, material,
                    f"metallic: reverse inference rejected for {material}: specular "
                    f"face is connected ({face_conn}) while baseColor is a constant")
            return None
        face_val = _as_rgb(face_record["value"])
        if face_val is None or _rgb_diff(face_val, base_val) > _TOL_FACE:
            _report(issues, log, material,
                    f"metallic: reverse inference rejected for {material}: constant "
                    "specular face does not match constant baseColor for direct texture "
                    "topology")
            return None
        base_override = {"value": tuple(base_val), "connection": None}
        face_note = ("constant baseColor is shared into specular face; per-pixel "
                     "f0*(1-m)+C*m mixing remains unavailable")
    else:
        _report(issues, log, material,
                f"metallic: reverse inference rejected for {material}: baseColor is "
                "unreadable for texture metallic topology")
        return None
    overrides = {
        "metallic": {"value": None, "connection": candidate},
        "baseColor": base_override,
        "baseColorWeight": {"value": 1.0, "connection": None},
    }
    _report(issues, log, material,
            f"metallic: reverse inference matched direct metallic texture approximation "
            f"family for {material}: metallic mean {scalar:.6g}, exponent {p:.6g}, "
            f"inverse plug {weight_conn}; no history marker exists, so a hand-built "
            "material matching the same graph is indistinguishable; review")
    _report(issues, log, material,
            f"metallic: original metallic texture output channel cannot be uniquely "
            f"recovered from inverse plug {weight_conn}; assuming canonical {candidate} "
            f"on {node}, while other channel/alpha connections could produce the same "
            "graph; review and do not modify the shared file")
    _report(issues, log, material,
            f"metallic: textured metallic forward approximation losses apply "
            f"({face_note}); source texture statistics are static and the split/exponents "
            "are fitted on limited samples; review")
    return overrides


def _extract_constant_family(config, material, model, inputs, native, base_conn,
                             base_val, m, p, dg_value, log, issues):
    f0 = float(model["f0"])
    face_record = native["face"]
    face_conn = face_record["connection"]
    degenerate_face = False
    base_texture_intermediate = False
    if base_conn:
        if face_conn:
            if face_conn != base_conn:
                return _reject_override(issues, log, material,
                               f"specular face connection {face_conn} does not match "
                               f"baseColor connection {base_conn}")
            if 1.0 - m > _M_ONE_EPS:
                return _reject_override(issues, log, material,
                               "specular face directly reuses the baseColor texture "
                               f"but inferred m={m:.6g} is not 1")
        else:
            face_val = _as_rgb(face_record["value"])
            if face_val is None:
                return _reject_override(issues, log, material,
                               "specular face color is unreadable")
            if m <= _M_ONE_EPS:
                if _rgb_diff(face_val, (f0, f0, f0)) > _TOL_ATTR:
                    return _reject_override(issues, log, material,
                                   f"constant specular face {face_val} must equal f0 "
                                   f"({f0}) when inferred m=0 with a textured baseColor")
            elif 1.0 - m <= _M_ONE_EPS:
                return _reject_override(issues, log, material,
                               "specular face must reuse the baseColor texture when "
                               "inferred m=1 with a textured baseColor")
            else:
                stats = _read_stats(base_conn, log, material, issues,
                                    context=" (baseColor linear mean for reverse face check)")
                mean_rgb = _as_rgb(stats.get("mean")) if stats else None
                if mean_rgb is None:
                    return _reject_override(issues, log, material,
                                   "baseColor texture statistics are unavailable; "
                                   "cannot cross-check specular face formula")
                expected = tuple(f0 * (1.0 - m) + mean_rgb[i] * m for i in range(3))
                if _rgb_diff(face_val, expected) > _TOL_FACE:
                    return _reject_override(issues, log, material,
                                   f"constant specular face {face_val} does not match "
                                   f"f0*(1-m)+mean(C)*m={expected}")
                base_texture_intermediate = True
        base_override = {"value": None, "connection": base_conn}
    else:
        if face_conn:
            return _reject_override(issues, log, material,
                           f"specular face is connected ({face_conn}) while baseColor "
                           "is a constant")
        face_val = _as_rgb(face_record["value"])
        if face_val is None:
            return _reject_override(issues, log, material,
                           "specular face color is unreadable")
        expected = tuple(f0 * (1.0 - m) + base_val[i] * m for i in range(3))
        residual = _rgb_diff(face_val, expected)
        if residual > _TOL_FACE:
            return _reject_override(issues, log, material,
                           f"specular face {face_val} does not match "
                           f"f0*(1-m)+C*m={expected} (max residual {residual:.6g})")
        channel_m = []
        for i in range(3):
            if abs(base_val[i] - f0) > _C_CH_EPS:
                channel_m.append((face_val[i] - f0) / (base_val[i] - f0))
        if channel_m:
            mean_m = sum(channel_m) / len(channel_m)
            spread = max(channel_m) - min(channel_m)
            if spread > _TOL_M or abs(mean_m - m) > _TOL_M:
                return _reject_override(issues, log, material,
                               f"face channels infer m={mean_m:.6g} with spread "
                               f"{spread:.6g}, inconsistent with exponent m={m:.6g}")
        else:
            degenerate_face = True
        base_override = {"value": tuple(base_val), "connection": None}
    if not _is_number(dg_value):
        return _reject_override(issues, log, material,
                       "baseColorWeight/diffuseGain is unreadable for constant family")
    dg = float(dg_value)
    if dg < -_TOL_ATTR:
        return _reject_override(issues, log, material,
                       f"diffuse gain {dg:.6g} is negative")
    one_minus = 1.0 - m
    b_unrecoverable = False
    near_one_unstable = False
    zero_weight = False
    if one_minus <= _M_ONE_EPS:
        if abs(dg) > _TOL_ATTR:
            return _reject_override(issues, log, material,
                           f"diffuse gain {dg:.6g} is nonzero at inferred m=1")
        b_value = 1.0
        b_unrecoverable = True
    else:
        b_value = dg / one_minus
        if b_value < -_TOL_ATTR:
            return _reject_override(issues, log, material,
                           f"recovered baseColorWeight B={b_value:.6g} is negative")
        b_value = max(0.0, b_value)
        if abs(dg) <= _TOL_ATTR:
            zero_weight = True
        if one_minus <= _NEAR_ONE_WARN:
            near_one_unstable = True
    overrides = {
        "metallic": {"value": float(m), "connection": None},
        "baseColor": base_override,
        "baseColorWeight": {"value": float(b_value), "connection": None},
    }
    _report(issues, log, material,
            f"metallic: reverse inference matched constant parameter family for "
            f"{material}: m={m:.6g}, B={b_value:.6g}, exponent={p:.6g}; no history "
            "marker exists, so a hand-built material matching this family is "
            "indistinguishable; review")
    if degenerate_face:
        _report(issues, log, material,
                f"metallic: baseColor channels are all near f0={f0}; specular face "
                "gives no independent metallic evidence and m relies on exponent "
                f"{model['exponent']}; review")
    if b_unrecoverable:
        _report(issues, log, material,
                "metallic: baseColorWeight B is unobservable at m=1 because diffuse "
                "gain is zero; assuming B=1; review base color weight")
    if near_one_unstable:
        _report(issues, log, material,
                f"metallic: inferred m={m:.6g} is close to 1; recovered "
                f"baseColorWeight B={b_value:.6g} from diffuse gain is ill-conditioned; "
                "review base color weight and metallic evidence")
    if zero_weight:
        _report(issues, log, material,
                "metallic: diffuse gain is zero while inferred m<1; recovered B=0 "
                "(zero gain alone is not evidence of m=1); review")
    if base_texture_intermediate:
        _report(issues, log, material,
                "metallic: constant m with textured baseColor used a linear base "
                "mean for specular face; local reflection texture is lost and the "
                "static estimate will not follow texture changes; review")
    if base_conn and abs(1.0 - m) <= _M_ONE_EPS:
        _report(issues, log, material,
                "metallic: baseColor texture is shared into specular face at m=1; "
                "Artistic Fresnel parameter mapping remains approximate; review")
    return overrides


def extract_metallic(config, material, inputs, logger=None):
    """Infer original metallic inputs from a metallic-model source material.

    Returns ``(overrides, issue_strings)`` where ``overrides`` has the same
    shape as ``inputs`` (``{common_name: {"value": ..., "connection": plug}}``).
    """
    log = _log_or_default(logger)
    model = getattr(config, "metallic_model", None)
    if not isinstance(model, dict) or not model:
        return {}, []
    issues = []
    if not _validate_model(model, issues, log, material):
        return {}, issues
    inputs = inputs if isinstance(inputs, dict) else {}
    native = {}
    for key in _PLUG_KEYS:
        record = _read_material_attr(material, model[key], log, issues)
        if not record["ok"]:
            return {}, issues
        native[key] = record
    template = _check_template(model, material, native, log, issues)
    if isinstance(template, str):
        return _reject(issues, log, material, template)
    p = template
    base_conn, base_val_raw = _common_value(
        config, material, inputs, "baseColor", log, issues)
    base_val = _as_rgb(base_val_raw) if base_conn is None else None
    if base_conn is None and base_val is None:
        return _reject(issues, log, material,
                       "baseColor/diffuseColor value or connection is unreadable")
    weight_conn, dg_value = _common_value(
        config, material, inputs, "baseColorWeight", log, issues)
    if weight_conn is not None:
        overrides = _extract_texture_metallic(
            config, material, model, inputs, native, base_conn, base_val, p,
            weight_conn, log, issues)
        if overrides is None:
            return {}, issues
        return overrides, issues
    m = _infer_m_from_power(model, p)
    if m is None:
        return _reject(
            issues, log, material,
            f"{model['exponent']}={p!r} is outside the configured constant parameter "
            f"family [{min(float(model['metal_power']), float(model['dielectric_power']))}, "
            f"{max(float(model['metal_power']), float(model['dielectric_power']))}]")
    overrides = _extract_constant_family(
        config, material, model, inputs, native, base_conn, base_val, m, p,
        dg_value, log, issues)
    return overrides, issues
