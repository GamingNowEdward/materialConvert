import maya.cmds as cmds

from ..logger import get_logger

RENDERER_SHORT = {"arnold": "ai", "redshift": "rs", "vray": "vray"}

# Shared place2dTexture -> file connection definition. Attribute names match on
# both ends except the UV/filter outputs. The Material Builder and the
# bump/normal converter both consume this list, so it lives here as the single
# source instead of being duplicated in each module.
P2D_ATTRS = ['coverage', 'translateFrame', 'rotateFrame', 'mirrorU', 'mirrorV',
             'stagger', 'wrapU', 'wrapV', 'repeatUV', 'offset', 'rotateUV', 'noiseUV']

P2D_CONNECTIONS = [(attr, attr) for attr in P2D_ATTRS] + [
    ("outUV", "uvCoord"),
    ("outUvFilterSize", "uvFilterSize"),
]

_SOURCE = "node_utils"


def _log_or_default(logger):
    return logger or get_logger()


def find_connected_bn_node(material, config, cmds_module, logger):
    """Find a configured bump/normal output feeding any input on this material.

    Query actual connections only. Listing nodes by configured type makes Maya
    emit warnings for renderer plugins that are not loaded.
    """
    inputs = cmds_module.listConnections(
        material, source=True, destination=False) or []
    for node in dict.fromkeys(inputs):
        try:
            _, cfg = config.find_bn_renderer(cmds_module.nodeType(node))
            if not cfg or not cfg.output:
                continue
            destinations = cmds_module.listConnections(
                f"{node}.{cfg.output}", source=False, destination=True) or []
            if material in destinations:
                return node
        except Exception as exc:
            logger.warn(f"Cannot inspect bump/normal input {node}: {exc}",
                        source=_SOURCE, nodes=(material, node))
    return None


def node_name_from_plug(plug):
    """Return the node portion of a Maya plug string.

    Maya node names do not contain ``.``; the first dot separates the node
    from its attribute path.  Only pass actual Maya plug strings such as
    ``"pSphere1.tx"`` or ``"pSphere1.rotatePivot.translateX"``.
    """
    return (plug or "").split(".", 1)[0]


def get_materials_from_selection(logger=None):
    log = _log_or_default(logger)
    materials = []
    seen = set()
    selection = cmds.ls(sl=True) or []

    log.debug(f"Scanning {len(selection)} selected node(s) for materials", source=_SOURCE, nodes=tuple(selection))

    # Rely on Maya's own material filter: an `outColor` existence check also
    # matches textures/utilities (file, layeredTexture, ramp), which are not
    # materials and would only produce "unknown source material type" failures.
    try:
        selected_materials = cmds.ls(selection, materials=True) or []
    except Exception as exc:
        log.warn(f"Failed to filter selected material nodes: {exc}", source=_SOURCE, nodes=tuple(selection))
        selected_materials = []

    for node in selected_materials:
        if node not in seen:
            seen.add(node)
            materials.append(node)
            log.debug(f"Selected node is a material: {node}", source=_SOURCE, nodes=(node,))

    if not materials:
        shapes = cmds.ls(sl=True, dag=True, shapes=True, noIntermediate=True) or []
        log.debug(
            f"No direct material nodes found; tracing {len(shapes)} shape(s) through shading engines",
            source=_SOURCE,
            nodes=tuple(shapes),
        )
        for shape in shapes:
            try:
                sgs = cmds.listConnections(shape, type="shadingEngine") or []
            except Exception as exc:
                log.warn(f"Failed to list shading engines for {shape}: {exc}", source=_SOURCE, nodes=(shape,))
                continue

            if not sgs:
                log.debug(f"No shading engine found on {shape}", source=_SOURCE, nodes=(shape,))
                continue
            for sg in sgs:
                try:
                    mats = cmds.listConnections(f"{sg}.surfaceShader", source=True, destination=False) or []
                except Exception as exc:
                    log.warn(f"Failed to list surfaceShader connections on {sg}: {exc}", source=_SOURCE, nodes=(sg,))
                    continue
                for mat_node in mats:
                    if mat_node not in seen:
                        seen.add(mat_node)
                        materials.append(mat_node)
                        log.debug(f"Found material {mat_node} via {sg}", source=_SOURCE, nodes=(mat_node, sg))

    if not materials:
        log.warn("No materials found on selection.", source=_SOURCE)
    else:
        log.info(f"Found {len(materials)} material(s) from selection", source=_SOURCE, nodes=tuple(materials))

    return materials


def identify_node_type(material, logger=None):
    node_type = cmds.nodeType(material)
    _log_or_default(logger).debug(f"Identified {material} as {node_type}", source=_SOURCE, nodes=(material,))
    return node_type


def collect_attribute_info(material, attr_names, logger=None):
    log = _log_or_default(logger)
    info = {}
    log.debug(f"Collecting {len(attr_names)} attribute(s) from {material}", source=_SOURCE, nodes=(material,))

    for attr_name in attr_names:
        value = None
        connection = None
        plug = f"{material}.{attr_name}"

        try:
            plug_exists = cmds.objExists(plug)
        except Exception as exc:
            log.warn(f"Failed to query existence of {plug}: {exc}", source=_SOURCE, nodes=(node_name_from_plug(plug),))
            plug_exists = False

        if not plug_exists:
            info[attr_name] = {"value": None, "connection": None, "plug": None}
            log.debug(f"{plug}: plug does not exist, skipped", source=_SOURCE, nodes=(node_name_from_plug(plug),))
            continue

        try:
            connections = cmds.listConnections(plug, plugs=True, source=True) or []
        except Exception as exc:
            log.warn(f"Failed to list connections for {plug}: {exc}", source=_SOURCE, nodes=(node_name_from_plug(plug),))
            connections = []

        if connections:
            src_plug = connections[0]
            src_node = src_plug.split(".")[0]
            connection = {"node": src_node, "plug": src_plug}
            log.debug(f"{plug}: connected from {src_plug}", source=_SOURCE, nodes=(node_name_from_plug(src_plug),))
        else:
            try:
                value = cmds.getAttr(plug)
                if isinstance(value, list) and value and isinstance(value[0], (tuple, list)):
                    value = value[0]
                log.debug(f"{plug}: value={value!r}", source=_SOURCE, nodes=(node_name_from_plug(plug),))
            except Exception as exc:
                value = None
                log.warn(f"Failed to read value from {plug}: {exc}", source=_SOURCE, nodes=(node_name_from_plug(plug),))

        info[attr_name] = {"value": value, "connection": connection, "plug": plug}

    return info


def is_cc_node(node, config, logger=None):
    """Return whether *node* is a configured color-correction node.

    The supported types come from ``colorCorrection.json`` through
    ``ConfigLoader`` so renderer extensions do not require a code edit here.
    """
    log = _log_or_default(logger)
    try:
        result = cmds.nodeType(node) in config.get_all_cc_types()
        log.debug(f"CC node check {node}: {result}", source=_SOURCE, nodes=(node,))
        return result
    except Exception as exc:
        log.warn(f"Failed to identify CC node {node}: {exc}", source=_SOURCE, nodes=(node,))
        return False


def _hue_to_offset(value, cc_config):
    """Renderer hue value -> generic offset angle [-180, 180] (0 = no change)."""
    if not cc_config.hue_range:
        return value
    lo, hi = cc_config.hue_range
    if lo == -hi:
        return value * (180.0 / hi)
    center = cc_config.hue_center
    offset = value - center
    if offset > 180.0:
        offset -= 360.0
    elif offset < -180.0:
        offset += 360.0
    return offset


def _offset_to_hue(offset, cc_config):
    """Generic offset angle [-180, 180] -> renderer hue value."""
    if not cc_config.hue_range:
        return offset
    lo, hi = cc_config.hue_range
    if lo == -hi:
        return offset * (hi / 180.0)
    return (offset + cc_config.hue_center) % 360.0


def collect_cc_chain_params(cc_node, cc_config, logger=None, issues=None):
    log = _log_or_default(logger)
    params = {}

    for common_name, attr_name in [("gamma", cc_config.gamma), ("contrast", cc_config.contrast),
                                    ("gain", cc_config.gain), ("hue", cc_config.hue),
                                    ("saturation", cc_config.saturation)]:
        if not attr_name:
            continue
        try:
            val = cmds.getAttr(f"{cc_node}.{attr_name}")
            if common_name == "hue" and val is not None and cc_config.hue_range:
                val = _hue_to_offset(val, cc_config)
            params[common_name] = val
            log.debug(f"Read CC {cc_node}.{attr_name} = {val!r}", source=_SOURCE, nodes=(cc_node,))
        except Exception as exc:
            params[common_name] = None
            log.warn(f"Failed to read CC {cc_node}.{attr_name}: {exc}", source=_SOURCE, nodes=(cc_node,))
            if issues is not None:
                issues.append(
                    f"CC {cc_node}.{attr_name}: failed to read {common_name}: {exc}")

    input_plug = None
    if cc_config.input:
        try:
            conns = cmds.listConnections(f"{cc_node}.{cc_config.input}", plugs=True, source=True) or []
            if conns:
                input_plug = conns[0]
                log.debug(f"CC {cc_node} input connection: {input_plug}", source=_SOURCE, nodes=(cc_node,))
            else:
                log.debug(f"CC {cc_node} has no input connection on {cc_config.input}", source=_SOURCE, nodes=(cc_node,))
        except Exception as exc:
            log.warn(f"Failed to query CC input on {cc_node}.{cc_config.input}: {exc}", source=_SOURCE, nodes=(cc_node,))

    return params, input_plug


def create_cc_node(cc_config, base_name=None, logger=None):
    kwargs = {"asUtility": True}
    if base_name:
        kwargs["name"] = base_name
    node = cmds.shadingNode(cc_config.node_type, **kwargs)
    _log_or_default(logger).debug(f"Created CC node {node}", source=_SOURCE, nodes=(node,))
    return node


def set_cc_params(cc_node, params, cc_config, logger=None):
    log = _log_or_default(logger)
    issues = []
    param_map = {
        "gamma": cc_config.gamma,
        "contrast": cc_config.contrast,
        "gain": cc_config.gain,
        "hue": cc_config.hue,
        "saturation": cc_config.saturation,
    }

    for common_name, target_attr in param_map.items():
        if not target_attr:
            continue
        val = params.get(common_name)
        if val is None:
            continue
        write_val = val
        try:
            if common_name == "hue" and cc_config.hue_range:
                write_val = _offset_to_hue(val, cc_config)
            cmds.setAttr(f"{cc_node}.{target_attr}", write_val)
            log.debug(f"Set CC {cc_node}.{target_attr} = {write_val!r}", source=_SOURCE, nodes=(cc_node,))
        except Exception as exc:
            log.warn(f"Failed to set {target_attr} on {cc_node}: {exc}", source=_SOURCE, nodes=(cc_node,))
            issues.append(
                f"CC {cc_node}.{target_attr}: failed to set {common_name} "
                f"to {write_val!r}: {exc}")
    return issues


def create_target_material(node_type, base_name, logger=None):
    node = cmds.shadingNode(node_type, asShader=True, name=base_name)
    _log_or_default(logger).debug(f"Created material node {node} ({node_type})", source=_SOURCE, nodes=(node,))
    return node


def smart_connect(src_plug, dst_plug, logger=None):
    log = _log_or_default(logger)
    if not src_plug or not dst_plug:
        log.warn("smart_connect called with empty plug", source=_SOURCE, src=src_plug, dst=dst_plug, nodes=(node_name_from_plug(src_plug), node_name_from_plug(dst_plug)))
        return False

    try:
        if cmds.isConnected(src_plug, dst_plug):
            log.debug(f"Already connected: {src_plug} -> {dst_plug}", source=_SOURCE, nodes=(node_name_from_plug(src_plug), node_name_from_plug(dst_plug)))
            return True
    except Exception as exc:
        log.warn(f"Failed to check connection {src_plug} -> {dst_plug}: {exc}", source=_SOURCE, nodes=(node_name_from_plug(src_plug), node_name_from_plug(dst_plug)))

    errors = []
    try:
        cmds.connectAttr(src_plug, dst_plug, force=True)
        log.debug(f"Connected: {src_plug} -> {dst_plug}", source=_SOURCE, nodes=(node_name_from_plug(src_plug), node_name_from_plug(dst_plug)))
        return True
    except Exception as exc:
        errors.append(f"{src_plug}: {exc}")
        log.debug(f"Direct connect failed for {src_plug} -> {dst_plug}: {exc}; trying outColor fallback", source=_SOURCE, nodes=(node_name_from_plug(src_plug), node_name_from_plug(dst_plug)))

    src_node = src_plug.split(".")[0]
    try:
        cmds.connectAttr(f"{src_node}.outColor", dst_plug, force=True)
        log.info(f"Connected via outColor fallback: {src_node}.outColor -> {dst_plug}", source=_SOURCE, nodes=(src_node, node_name_from_plug(dst_plug)))
        return True
    except Exception as exc:
        errors.append(f"{src_node}.outColor: {exc}")
        log.debug(f"outColor fallback failed for {src_node} -> {dst_plug}: {exc}; trying outAlpha fallback", source=_SOURCE, nodes=(src_node, node_name_from_plug(dst_plug)))

    try:
        cmds.connectAttr(f"{src_node}.outAlpha", dst_plug, force=True)
        log.info(f"Connected via outAlpha fallback: {src_node}.outAlpha -> {dst_plug}", source=_SOURCE, nodes=(src_node, node_name_from_plug(dst_plug)))
        return True
    except Exception as exc:  # noqa: silent-fallback collected then logged by the final warn
        errors.append(f"{src_node}.outAlpha: {exc}")

    log.warn(f"smart_connect failed: {src_plug} -> {dst_plug}: {' | '.join(errors)}", source=_SOURCE, nodes=(node_name_from_plug(src_plug), node_name_from_plug(dst_plug)))
    return False


def get_displacement_node_from_sg(shading_engine, logger=None):
    log = _log_or_default(logger)
    try:
        conns = cmds.listConnections(f"{shading_engine}.displacementShader", source=True, destination=False) or []
        if conns:
            log.debug(f"Displacement node for {shading_engine}: {conns[0]}", source=_SOURCE, nodes=(shading_engine, conns[0]))
            return conns[0]
        log.debug(f"No displacementShader connected to {shading_engine}", source=_SOURCE, nodes=(shading_engine,))
    except Exception as exc:
        log.warn(f"Failed to query displacementShader on {shading_engine}: {exc}", source=_SOURCE, nodes=(shading_engine,))
    return None
