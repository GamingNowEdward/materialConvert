"""Read-only conversion preview and pre-execution revalidation.

This module never edits the Maya scene: it only queries node types, UUIDs,
connections, attributes, switches, and plugin load state.  Preview is an
advisory analysis and cannot prove that node creation or final wiring will
succeed; execution still goes through the existing converter transaction and
reports ``ConversionResult`` outcomes.

The report model is kept separate from ``ConversionResult`` because a preview
describes *potential* work for every material (including Skipped/Blocked
items), while ``ConversionResult`` describes what actually happened during a
conversion.
"""

import time
import uuid
from dataclasses import dataclass, field

import maya.cmds as cmds

from .bump_reader import BumpReader
from .config_loader import ConfigLoader
from .conversion_rules import (
    INDEPENDENT_TO_FOLDED,
    classify_limitations,
    folded_weight_keys,
    limitation_connected,
    resolve_limitations,
    resolve_weight_rules,
)
from .logger import get_logger
from .node_utils import find_connected_bn_node

_SOURCE = "ConversionPreview"
DRY_RUN_SOURCE = "DryRun"

STATUS_READY = "Ready"
STATUS_WARNING = "Warning"
STATUS_BLOCKED = "Blocked"
STATUS_SKIPPED = "Skipped"

_DRY_RUN_LEVELS = {
    STATUS_READY: "info",
    STATUS_WARNING: "warn",
    STATUS_BLOCKED: "error",
    STATUS_SKIPPED: "skip",
}

SEVERITY_BLOCKED = "blocked"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"
SEVERITY_SKIP = "skip"

PLUGIN_LOADED = "loaded"
PLUGIN_NOT_LOADED = "not_loaded"
PLUGIN_UNAVAILABLE = "unavailable"
PLUGIN_UNDETERMINED = "undetermined"
PLUGIN_NOT_REQUIRED = "not_required"

_SPECIAL_COMMON_ATTRS = {"normal_bump", "displacementScale", "displacementTexture"}
_ALPHA_SKIP = {"opacity", "displacementScale", "displacementTexture"}


@dataclass
class PreviewFinding:
    """One diagnostic reason attached to a material preview."""

    code: str
    severity: str
    message: str
    channel: str = ""
    nodes: list = field(default_factory=list)
    suggestion: str = ""

    def signature(self):
        return (
            self.code,
            self.severity,
            self.channel,
            self.message,
            tuple(self.nodes or ()),
        )


@dataclass
class MaterialPreview:
    """Read-only preview analysis of one source material."""

    material: str
    uuid: str = ""
    source_type: str = ""
    target: str = ""
    status: str = STATUS_READY
    reasons: list = field(default_factory=list)
    sgs: list = field(default_factory=list)
    channels: list = field(default_factory=list)
    summary: str = ""
    unverified: list = field(default_factory=list)
    # Snapshot used by revalidation; not shown in the table.
    state: dict = field(default_factory=dict, repr=False)

    @property
    def issues(self):
        return [reason for reason in self.reasons
                if reason.severity in (SEVERITY_WARNING, SEVERITY_BLOCKED)]

    @property
    def warnings(self):
        return [reason for reason in self.reasons
                if reason.severity == SEVERITY_WARNING]

    @property
    def blocked_reasons(self):
        return [reason for reason in self.reasons
                if reason.severity == SEVERITY_BLOCKED]


def _new_run_id():
    return "dryrun-" + uuid.uuid4().hex


@dataclass
class ConversionPreviewReport:
    """Preview report for one material queue and one target type."""

    target: str
    materials: list = field(default_factory=list)
    scene_signature: dict = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    run_id: str = field(default_factory=_new_run_id)

    def get(self, material):
        for item in self.materials:
            if item.material == material:
                return item
        return None

    @property
    def material_names(self):
        return [item.material for item in self.materials]

    def summary(self):
        summary = {
            "total": 0,
            "ready": 0,
            "warning": 0,
            "blocked": 0,
            "skipped": 0,
            "issues": 0,
        }
        for item in self.materials:
            summary["total"] += 1
            key = item.status.lower()
            if key in summary:
                summary[key] += 1
            summary["issues"] += len(item.issues)
        return summary

    def is_current_for(self, target):
        return self.target == target


@dataclass
class RevalidationResult:
    """Outcome of re-checking one material immediately before execution."""

    ok: bool
    reason: str = ""
    status: str = ""
    findings: list = field(default_factory=list)


def _freeze(value):
    """Convert values to a deterministic, hashable comparison form."""
    if isinstance(value, dict):
        return tuple(sorted((str(k), _freeze(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)


def _resolve_cmds(cmds_module):
    return cmds_module if cmds_module is not None else cmds


class ConversionPreviewer:
    """Read-only scene analyzer backing preview and execution revalidation."""

    def __init__(self, config=None, cmds_module=None, logger=None):
        self.config = config or ConfigLoader()
        self.cmds = _resolve_cmds(cmds_module)
        self.log = logger or get_logger()

    # ------------------------------------------------------------------ #
    # Read-only scene helpers
    # ------------------------------------------------------------------ #

    def _scene_signature(self):
        signature = {"scene_name": ""}
        try:
            name = self.cmds.file(query=True, sceneName=True)
            signature["scene_name"] = name or ""
        except Exception as exc:
            self.log.debug(f"Could not read scene name for preview signature: {exc}",
                           source=_SOURCE)
            signature["error"] = str(exc)
        return signature

    def _node_type(self, node):
        return self.cmds.nodeType(node)

    def _node_uuid(self, node):
        if not node:
            return None
        try:
            result = self.cmds.ls(node, uuid=True)
        except Exception as exc:
            self.log.debug(f"Could not read UUID for {node}: {exc}",
                           source=_SOURCE, nodes=(str(node),))
            return None
        if isinstance(result, str):
            return result or None
        if isinstance(result, (list, tuple)) and result:
            return result[0] or None
        return None

    def _is_locked(self, plug):
        """Return lock state, or None when the lock state cannot be read."""
        try:
            return bool(self.cmds.getAttr(plug, lock=True))
        except Exception as exc:
            self.log.debug(f"Could not read lock state for {plug}: {exc}",
                           source=_SOURCE)
            return None

    def _plugin_state(self, plugin):
        """Return ``(state, detail)`` without ever loading a plugin."""
        if not plugin:
            return PLUGIN_NOT_REQUIRED, ""
        try:
            loaded = self.cmds.pluginInfo(plugin, query=True, loaded=True)
        except Exception as exc:
            first_error = str(exc)
            self.log.debug(f"pluginInfo loaded query failed for '{plugin}': {exc}",
                           source=_SOURCE)
            try:
                path = self.cmds.pluginInfo(plugin, query=True, path=True)
            except Exception as path_exc:
                self.log.debug(f"pluginInfo path query failed for '{plugin}': {path_exc}",
                               source=_SOURCE)
                combined = f"{first_error} {path_exc}".lower()
                if ("not found" in combined or "could not find" in combined
                        or "mayapath" in combined):
                    return PLUGIN_UNAVAILABLE, first_error
                return PLUGIN_UNDETERMINED, first_error
            if path:
                return PLUGIN_NOT_LOADED, first_error
            return PLUGIN_UNAVAILABLE, first_error
        if loaded:
            return PLUGIN_LOADED, ""
        return PLUGIN_NOT_LOADED, ""

    def _list_sgs(self, source_mat, output_attr):
        try:
            sgs = self.cmds.listConnections(
                f"{source_mat}.{output_attr}", type="shadingEngine") or []
            result = []
            for sg in sgs:
                if sg not in result:
                    result.append(sg)
            return result, True
        except Exception as exc:
            self.log.warn(f"Failed to query shading engines for {source_mat}: {exc}",
                          source=_SOURCE, nodes=(source_mat,))
            return [], False

    # ------------------------------------------------------------------ #
    # Attribute / channel collection
    # ------------------------------------------------------------------ #

    def _collect_source_attrs(self, source_mat, source_config):
        attrs_to_collect = []
        for common_attr in self.config.get_common_attrs():
            maya_attr = source_config.get_maya_attr(common_attr)
            if maya_attr and maya_attr not in attrs_to_collect:
                attrs_to_collect.append(maya_attr)
        bump_attr = source_config.attr_map.get("normal_bump", "")
        if bump_attr and bump_attr not in attrs_to_collect:
            attrs_to_collect.append(bump_attr)

        # Only connections are relevant here. Querying every disconnected value
        # evaluates the shading network without adding evidence for the report.
        # Let query failures reach the per-material boundary, never treat them
        # as proof that a channel is unconnected.
        info = {}
        for attr_name in attrs_to_collect:
            plug = f"{source_mat}.{attr_name}"
            if not self.cmds.objExists(plug):
                continue
            sources = self.cmds.listConnections(
                plug, plugs=True, source=True, destination=False) or []
            if sources:
                source = sources[0]
                info[attr_name] = {"connection": {
                    "node": source.split(".", 1)[0], "plug": source,
                }}
        return info

    # ------------------------------------------------------------------ #
    # Analysis sections
    # ------------------------------------------------------------------ #

    def _read_switch(self, switches, plug, findings, label):
        if plug in switches:
            recorded = switches[plug]
            return (None, False) if recorded == "unreadable" else (recorded, True)
        try:
            value = self.cmds.getAttr(plug)
        except Exception as exc:
            self.log.debug(f"Could not read key switch {plug}: {exc}",
                           source=_SOURCE)
            switches[plug] = "unreadable"
            findings.append(PreviewFinding(
                code="switch_unreadable",
                severity=SEVERITY_WARNING,
                message=f"Could not read key switch {plug}: {exc}",
                nodes=[plug.split(".", 1)[0]],
                suggestion=f"Verify {label} manually before converting.",
            ))
            return None, False
        switches[plug] = value
        return value, True

    def _resolve_inverted_attrs(self, source_mat, source_config, target_config,
                                switches, findings):
        inverted = set()
        for common_attr, spec in source_config.get_inverts().items():
            if not source_config.get_maya_attr(common_attr):
                continue
            if spec is True:
                inverted.add(common_attr)
                continue
            if not isinstance(spec, dict):
                findings.append(PreviewFinding(
                    code="inversion_spec_invalid",
                    severity=SEVERITY_WARNING,
                    message=f"Invalid invert declaration for {common_attr}: {spec!r}",
                    channel=common_attr,
                    nodes=[source_mat],
                    suggestion="Fix the renderer invert configuration.",
                ))
                continue
            toggle_attr = spec.get("attribute")
            toggle_value = spec.get("value")
            if not toggle_attr or toggle_value is None:
                findings.append(PreviewFinding(
                    code="inversion_spec_invalid",
                    severity=SEVERITY_WARNING,
                    message=f"Incomplete invert declaration for {common_attr}: {spec!r}",
                    channel=common_attr,
                    nodes=[source_mat],
                    suggestion="Fix the renderer invert configuration.",
                ))
                continue
            plug = f"{source_mat}.{toggle_attr}"
            actual, ok = self._read_switch(switches, plug, findings, "the inversion switch")
            if not ok:
                # The converter assumes glossiness/inverted when the switch
                # cannot be read, so preview reports that assumption.
                inverted.add(common_attr)
                continue
            if actual == toggle_value:
                inverted.add(common_attr)

        effective = sorted(common_attr for common_attr in inverted
                           if target_config.get_maya_attr(common_attr))
        if effective:
            channel_label = ", ".join(effective)
            findings.append(PreviewFinding(
                code="inversion_required",
                severity=SEVERITY_WARNING,
                message=(f"Inversion (1 - value) will be applied to: "
                         f"{channel_label}"),
                channel=channel_label,
                nodes=[source_mat],
                suggestion=("Confirm the source uses the glossiness/inverted "
                            "convention before converting."),
            ))
        return inverted

    def _find_cc_chain(self, connection, source_config, switches, findings):
        """Read-only reproduction of CC chain discovery and topology planning."""
        node = connection.get("node")
        conn_plug = connection.get("plug")
        if not node or not conn_plug:
            return None
        node_type = self._node_type(node)
        cc_renderer = self.config.identify_cc_renderer(node_type)
        cc_node = None
        if cc_renderer:
            cc_node = node
        else:
            history = self.cmds.listHistory(node, future=False, pdo=True) or []
            for history_name in history:
                if history_name == node:
                    continue
                history_type = self._node_type(history_name)
                history_renderer = self.config.identify_cc_renderer(history_type)
                if history_renderer:
                    cc_node = history_name
                    cc_renderer = history_renderer
                    break
        if not cc_node:
            return None

        cc_config = self.config.get_color_correction_config(cc_renderer)
        if not cc_config:
            return {
                "cc_node": cc_node,
                "cc_uuid": self._node_uuid(cc_node),
                "cc_type": self._node_type(cc_node),
                "cc_renderer": cc_renderer,
                "output_plug": conn_plug,
                "source_output_attr": None,
                "cc_out_dests": [],
                "input_plug": None,
                "topology": "unsupported",
                "mid": None,
                "mid_dests": [],
                "reason": f"no color correction config for {cc_renderer}",
            }

        source_output_attr = None
        holder, _sep, attr = conn_plug.partition(".")
        if holder == cc_node and attr:
            source_output_attr = attr

        attrs = []
        for candidate in (cc_config.output, source_output_attr):
            if candidate and candidate not in attrs:
                attrs.append(candidate)
        cc_out_dests = []
        for output_attr in attrs:
            dests = self.cmds.listConnections(
                f"{cc_node}.{output_attr}", plugs=True, source=False) or []
            for dest in dests:
                if dest not in cc_out_dests:
                    cc_out_dests.append(dest)

        input_plug = None
        if cc_config.input:
            input_conns = self.cmds.listConnections(
                f"{cc_node}.{cc_config.input}", plugs=True, source=True) or []
            if input_conns:
                input_plug = input_conns[0]

        topology = "direct"
        mid = None
        mid_dests = []
        reason = ""
        output_holder = conn_plug.split(".", 1)[0]
        if not conn_plug or output_holder == cc_node:
            topology = "direct"
        else:
            mid = output_holder
            mid_dests = [dest for dest in cc_out_dests
                         if dest.split(".", 1)[0] == output_holder]
            if not mid_dests:
                topology = "unsupported"
                reason = f"multi-hop CC chain through {output_holder}"
            else:
                for dest in mid_dests:
                    upstream = self.cmds.listConnections(
                        dest, source=True, destination=False, plugs=True) or []
                    if (len(upstream) != 1
                            or upstream[0].split(".", 1)[0] != cc_node):
                        topology = "unsupported"
                        reason = f"multi-hop CC chain through {output_holder}"
                        break
                if topology != "unsupported":
                    topology = "single_hop"

        return {
            "cc_node": cc_node,
            "cc_uuid": self._node_uuid(cc_node),
            "cc_type": self._node_type(cc_node),
            "cc_renderer": cc_renderer,
            "output_plug": conn_plug,
            "source_output_attr": source_output_attr,
            "cc_out_dests": sorted(cc_out_dests),
            "input_plug": input_plug,
            "input_node_uuid": (self._node_uuid(input_plug.split(".", 1)[0])
                                if input_plug else None),
            "topology": topology,
            "mid": mid,
            "mid_dests": sorted(mid_dests),
            "reason": reason,
        }

    def _analyze_chains(self, source_mat, source_config, target_config,
                        source_renderer, target_renderer, attr_info, findings,
                        consumed_weights):
        channels = {}
        cc_topology = []
        target_cc_config = self.config.get_color_correction_config(target_renderer)
        for common_attr in self.config.get_common_attrs():
            src_attr = source_config.get_maya_attr(common_attr)
            if not src_attr:
                continue
            data = attr_info.get(src_attr, {})
            connection = data.get("connection")
            if connection:
                connection_node = connection.get("node")
                channels[common_attr] = {
                    "source_attr": src_attr,
                    "plug": connection.get("plug"),
                    "node_uuid": (self._node_uuid(connection_node)
                                  if connection_node else None),
                }
                folded = common_attr in consumed_weights
                if (common_attr not in _SPECIAL_COMMON_ATTRS and not folded
                        and not target_config.get_maya_attr(common_attr)):
                    findings.append(PreviewFinding(
                        code="unmapped_connected_channel",
                        severity=SEVERITY_WARNING,
                        message=(f"Connected source channel '{common_attr}' "
                                 f"({src_attr} from {connection.get('plug')}) has "
                                 f"no mapping on target '{target_config.node_type}'; "
                                 f"it will not be converted"),
                        channel=common_attr,
                        nodes=[source_mat, connection.get("plug", "").split(".", 1)[0]],
                        suggestion=("Choose another target or add a mapping for "
                                    "this channel."),
                    ))
            else:
                channels[common_attr] = {
                    "source_attr": src_attr,
                    "plug": None,
                    "node_uuid": None,
                }

            if (not connection or common_attr in _SPECIAL_COMMON_ATTRS):
                continue
            try:
                cc_info = self._find_cc_chain(
                    connection, source_config, {}, findings)
            except Exception as exc:
                self.log.debug(f"Could not analyze CC chain for {common_attr}: {exc}",
                               source=_SOURCE)
                findings.append(PreviewFinding(
                    code="cc_check_failed",
                    severity=SEVERITY_BLOCKED,
                    message=(f"Could not analyze color correction for "
                             f"{common_attr}: {exc}"),
                    channel=common_attr,
                    nodes=[source_mat],
                    suggestion="Fix the scene read error and preview again.",
                ))
                continue
            if not cc_info:
                continue
            cc_info["common_attr"] = common_attr
            cc_info["source_attr"] = src_attr
            cc_topology.append(cc_info)
            if source_renderer != target_renderer and cc_info["topology"] == "unsupported":
                reason = cc_info.get("reason") or "unsupported CC chain"
                findings.append(PreviewFinding(
                    code="cc_unsupported_topology",
                    severity=SEVERITY_WARNING,
                    message=(f"Color correction for {common_attr} is not "
                             f"convertible: {reason}; the source network will be "
                             f"left unchanged"),
                    channel=common_attr,
                    nodes=[n for n in (cc_info.get("cc_node"), cc_info.get("mid")) if n],
                    suggestion=("Simplify the chain to a direct connection or one "
                                "intermediate node, or convert it manually."),
                ))
            if (source_renderer != target_renderer
                    and (not target_cc_config or not target_cc_config.node_type)):
                findings.append(PreviewFinding(
                    code="cc_target_mapping_missing",
                    severity=SEVERITY_WARNING,
                    message=(f"Target renderer '{target_renderer}' has no color "
                             f"correction node; color correction for {common_attr} "
                             f"will be bypassed"),
                    channel=common_attr,
                    nodes=[cc_info["cc_node"]],
                    suggestion=("Choose a target with color correction support or "
                                "remove the source color correction."),
                ))
        cc_topology.sort(key=lambda entry: entry.get("common_attr", ""))
        return channels, cc_topology

    def _trace_alpha_file(self, start, visited=None, depth=0):
        """Read-only mirror of the converter's alpha texture tracing."""
        if depth > 10 or not start:
            return None, False, ""
        if visited is None:
            visited = set()
        try:
            conns = self.cmds.listConnections(
                start, plugs=True, source=True, destination=False) or []
        except Exception as exc:
            self.log.debug(f"Could not trace alpha upstream from {start}: {exc}",
                           source=_SOURCE)
            return None, True, str(exc)

        for conn in conns:
            if conn.endswith(".outAlpha"):
                node = conn.split(".", 1)[0]
                try:
                    has_file = self.cmds.attributeQuery(
                        "fileTextureName", node=node, exists=True)
                except Exception as exc:
                    self.log.debug(
                        f"Could not query fileTextureName on {node}: {exc}",
                        source=_SOURCE)
                    return None, True, str(exc)
                if has_file:
                    return node, False, ""
                if node in visited:
                    continue
                visited.add(node)
                found, incomplete, error = self._trace_alpha_file(
                    node, visited, depth + 1)
                if found or error:
                    return found, incomplete, error

        for conn in conns:
            src_node = conn.split(".", 1)[0]
            if src_node in visited:
                continue
            visited.add(src_node)
            found, incomplete, error = self._trace_alpha_file(
                src_node, visited, depth + 1)
            if found or error:
                return found, incomplete, error
        return None, False, ""

    def _downstream_usage(self, file_node):
        """Inspect downstream users; reports incomplete evidence explicitly."""
        try:
            raw_dest_plugs = self.cmds.listConnections(
                file_node, plugs=True, source=False, destination=True) or []
        except Exception as exc:
            self.log.debug(f"Could not trace downstream uses of {file_node}: {exc}",
                           source=_SOURCE)
            return [], [], True

        dest_plugs = sorted({str(plug) for plug in raw_dest_plugs})
        used_by = set()
        incomplete = False
        visited = set()
        queue = [(plug.split(".", 1)[0], 0) for plug in dest_plugs]
        while queue:
            node, depth = queue.pop(0)
            if node == file_node or node in visited:
                continue
            visited.add(node)
            try:
                node_type = self.cmds.nodeType(node)
            except Exception as exc:
                self.log.debug(f"Could not identify downstream node {node}: {exc}",
                               source=_SOURCE)
                incomplete = True
                continue
            if self.config.get_material_config(node_type):
                used_by.add(node)
                continue
            if depth >= 6:
                incomplete = True
                continue
            try:
                next_plugs = self.cmds.listConnections(
                    node, plugs=True, source=False, destination=True) or []
            except Exception as exc:
                self.log.debug(f"Could not trace downstream from {node}: {exc}",
                               source=_SOURCE)
                incomplete = True
                continue
            for next_plug in next_plugs:
                queue.append((str(next_plug).split(".", 1)[0], depth + 1))
        return dest_plugs, sorted(used_by), incomplete

    def _analyze_alpha(self, source_mat, source_config, target_config,
                       target_renderer, attr_info, findings, consumed_weights):
        if target_renderer == "redshift":
            return {"targets": [], "shared_topology": {}}

        affected = {}
        attr_keys = list(target_config.attr_map)
        for key in consumed_weights:
            if key not in attr_keys:
                attr_keys.append(key)
        for common_attr in attr_keys:
            if common_attr in _ALPHA_SKIP:
                continue
            target_attr = target_config.get_maya_attr(common_attr)
            if not target_attr and common_attr not in consumed_weights:
                continue
            src_attr = source_config.get_maya_attr(common_attr)
            if not src_attr:
                continue
            data = attr_info.get(src_attr)
            if not data or not data.get("connection"):
                continue
            file_node, trace_incomplete, trace_error = self._trace_alpha_file(
                f"{source_mat}.{src_attr}")
            if trace_error:
                findings.append(PreviewFinding(
                    code="alpha_check_incomplete",
                    severity=SEVERITY_WARNING,
                    message=(f"Could not fully trace alpha/luminance use for "
                             f"{common_attr}: {trace_error}"),
                    channel=common_attr,
                    nodes=[source_mat],
                    suggestion="Check the texture chain manually before converting.",
                ))
                continue
            if not file_node:
                continue
            try:
                attr_exists = bool(self.cmds.attributeQuery(
                    "alphaIsLuminance", node=file_node, exists=True))
            except Exception as exc:
                self.log.debug(f"Could not inspect alphaIsLuminance on {file_node}: {exc}",
                               source=_SOURCE)
                findings.append(PreviewFinding(
                    code="alpha_check_failed",
                    severity=SEVERITY_WARNING,
                    message=(f"Could not inspect alphaIsLuminance on "
                             f"{file_node}: {exc}"),
                    channel=common_attr,
                    nodes=[file_node],
                    suggestion="Check the file node manually before converting.",
                ))
                continue
            if not attr_exists:
                continue
            try:
                current = bool(self.cmds.getAttr(f"{file_node}.alphaIsLuminance"))
            except Exception as exc:
                self.log.debug(f"Could not read alphaIsLuminance on {file_node}: {exc}",
                               source=_SOURCE)
                findings.append(PreviewFinding(
                    code="alpha_check_failed",
                    severity=SEVERITY_WARNING,
                    message=(f"Could not read alphaIsLuminance on "
                             f"{file_node}: {exc}"),
                    channel=common_attr,
                    nodes=[file_node],
                    suggestion="Check the file node manually before converting.",
                ))
                continue
            if current:
                continue
            entry = affected.get(file_node)
            if entry is None:
                dest_plugs, used_by, incomplete = self._downstream_usage(file_node)
                entry = {
                    "file": file_node,
                    "uuid": self._node_uuid(file_node),
                    "alphaIsLuminance": current,
                    "channels": [],
                    "used_by": used_by,
                    "dest_plugs": dest_plugs,
                    "incomplete": bool(incomplete or trace_incomplete),
                }
                affected[file_node] = entry
            if common_attr not in entry["channels"]:
                entry["channels"].append(common_attr)

        targets = []
        shared_topology = {}
        for file_node in sorted(affected):
            entry = affected[file_node]
            entry["channels"] = sorted(entry["channels"])
            targets.append(entry)
            shared_topology[file_node] = {
                "uuid": entry["uuid"],
                "alphaIsLuminance": entry["alphaIsLuminance"],
                "dest_plugs": entry["dest_plugs"],
                "used_by": entry["used_by"],
                "incomplete": entry["incomplete"],
            }
            channel_text = ", ".join(entry["channels"])
            findings.append(PreviewFinding(
                code="alpha_luminance_change",
                severity=SEVERITY_WARNING,
                message=(f"Conversion will enable Alpha Is Luminance on {file_node} "
                         f"(currently disabled) for channel(s) {channel_text}"),
                channel=channel_text,
                nodes=[file_node, source_mat],
                suggestion=("Verify the alpha/luminance interpretation of this "
                            "texture before converting."),
            ))
            is_shared = (len(entry["used_by"]) > 1
                         or len(entry["dest_plugs"]) > 1)
            if is_shared:
                if len(entry["used_by"]) > 1:
                    users = ", ".join(entry["used_by"])
                    detail = f"materials {users}"
                else:
                    detail = f"{len(entry['dest_plugs'])} downstream connection(s)"
                findings.append(PreviewFinding(
                    code="alpha_luminance_shared",
                    severity=SEVERITY_WARNING,
                    message=(f"{file_node}.outAlpha is shared by {detail}; "
                             f"changing alphaIsLuminance may affect other "
                             f"channels or materials"),
                    channel=channel_text,
                    nodes=[file_node] + list(entry["used_by"]),
                    suggestion=("Review every material using this shared texture "
                                "before converting."),
                ))
            if entry["incomplete"]:
                findings.append(PreviewFinding(
                    code="shared_evidence_incomplete",
                    severity=SEVERITY_WARNING,
                    message=(f"Only part of the downstream usage of file "
                             f"{file_node} could be inspected; evidence is "
                             f"incomplete"),
                    channel=channel_text,
                    nodes=[file_node],
                    suggestion=("Inspect all downstream users of this texture "
                                "before converting."),
                ))
        return {"targets": targets, "shared_topology": shared_topology}

    def _find_bn_node(self, source_mat, source_config, findings):
        bump_attr = source_config.attr_map.get("normal_bump", "")
        if bump_attr:
            try:
                conns = self.cmds.listConnections(
                    f"{source_mat}.{bump_attr}",
                    source=True, destination=False) or []
                known_types = self.config.get_all_bn_types()
                for candidate in conns:
                    try:
                        if self.cmds.nodeType(candidate) in known_types:
                            return candidate
                    except Exception as exc:
                        self.log.debug(
                            f"Could not identify bump/normal node {candidate}: {exc}",
                            source=_SOURCE)
            except Exception as exc:
                self.log.debug(f"Could not list bump/normal connections on {source_mat}: {exc}",
                               source=_SOURCE)
                findings.append(PreviewFinding(
                    code="normal_check_incomplete",
                    severity=SEVERITY_WARNING,
                    message=(f"Could not list bump/normal connections on "
                             f"{source_mat}.{bump_attr}: {exc}"),
                    nodes=[source_mat],
                    suggestion="Check the bump/normal node manually.",
                ))
        try:
            return find_connected_bn_node(source_mat, self.config, self.cmds, self.log)
        except Exception as exc:
            self.log.debug(f"Cannot inspect inputs on {source_mat}: {exc}", source=_SOURCE)
            findings.append(PreviewFinding(
                code="normal_check_incomplete", severity=SEVERITY_WARNING,
                message=f"Could not inspect bump/normal inputs on {source_mat}: {exc}",
                nodes=[source_mat],
                suggestion="Check the bump/normal node manually.",
            ))
            return None

    def _analyze_normal(self, source_mat, source_config, target_config,
                        source_renderer, target_renderer, switches, findings):
        src_cfg = self.config.get_bump_normal_config(source_renderer)
        if not src_cfg:
            return None

        def warn(node, plug, kind, exc):
            code = {"mode": "switch_unreadable", "scale": "normal_scale_unreadable"}
            findings.append(PreviewFinding(
                code=code.get(kind, "normal_check_incomplete"),
                severity=SEVERITY_WARNING,
                message=f"Could not read bump/normal {kind} on {plug}: {exc}",
                channel="normal_bump",
                nodes=[node],
                suggestion=f"Check {plug} and preview again before converting.",
            ))

        reader = BumpReader(self.cmds, warn, switches)
        collected = {}
        standalone = []
        for key, seg in (("bump", src_cfg.bump), ("normal", src_cfg.normal)):
            if seg is None:
                continue
            if seg.is_material_attribute:
                data = reader.material_input(source_mat, seg, key)
                if data:
                    data["node_type"] = source_config.node_type
                    collected[key] = data
            else:
                standalone.append(key)

        if standalone:
            bn_node = self._find_bn_node(source_mat, source_config, findings)
            if bn_node:
                try:
                    node_type = self._node_type(bn_node)
                except Exception as exc:
                    self.log.debug(f"Could not identify bump/normal node {bn_node}: {exc}",
                                   source=_SOURCE)
                    findings.append(PreviewFinding(
                        code="normal_check_incomplete",
                        severity=SEVERITY_WARNING,
                        message=f"Could not identify bump/normal node {bn_node}: {exc}",
                        nodes=[bn_node],
                        suggestion="Check the bump/normal node manually.",
                    ))
                    node_type = None
                if node_type:
                    bn_renderer, bn_cfg = self.config.find_bn_renderer(node_type)
                    if bn_cfg is not None and getattr(bn_cfg, "path", ""):
                        try:
                            path = self.cmds.getAttr(f"{bn_node}.{bn_cfg.path}")
                        except Exception as exc:
                            self.log.debug(
                                f"Could not read embedded texture path "
                                f"{bn_node}.{bn_cfg.path}: {exc}",
                                source=_SOURCE)
                            findings.append(PreviewFinding(
                                code="normal_embedded_path_unreadable",
                                severity=SEVERITY_WARNING,
                                message=(f"Could not read embedded texture path "
                                         f"{bn_node}.{bn_cfg.path}: {exc}"),
                                nodes=[bn_node],
                                suggestion="Verify the legacy normal node path.",
                            ))
                            path = ""
                        if path:
                            materialize = source_renderer != target_renderer
                            collected["normal"] = {
                                "scale": reader.scale(bn_node, bn_cfg),
                                "input_plug": None,
                                "is_normal": True,
                                "normal_space": "tangent",
                                "node": bn_node,
                                "uuid": self._node_uuid(bn_node),
                                "node_type": node_type,
                                "legacy": materialize,
                                "embedded_path": path,
                            }
                            if materialize:
                                findings.append(PreviewFinding(
                                    code="legacy_normal_materialization",
                                    severity=SEVERITY_WARNING,
                                    message=(f"Legacy normal node {bn_node} stores "
                                             f"its texture path internally; "
                                             f"conversion will create a file node "
                                             f"and place2dTexture (preview did not "
                                             f"create nodes)"),
                                    nodes=[bn_node],
                                    suggestion=("Verify the legacy texture path and "
                                                "UV chain before converting."),
                                ))
                    elif bn_cfg is None:
                        findings.append(PreviewFinding(
                            code="normal_node_unverified",
                            severity=SEVERITY_WARNING,
                            message=f"Unknown bump/normal node type {node_type} on {bn_node}",
                            nodes=[bn_node],
                            suggestion="Use a configured bump/normal node type.",
                        ))
                    else:
                        data = reader.node_input(
                            bn_node, node_type,
                            self.config.get_bump_normal_config(bn_renderer),
                            standalone[0])
                        data.update(node=bn_node, uuid=self._node_uuid(bn_node),
                                    node_type=node_type)
                        actual_key = "normal" if data["is_normal"] else "bump"
                        collected[actual_key] = data

        info = collected.get("bump") or collected.get("normal")
        if not info:
            return {"present": False}
        is_normal = bool(info.get("is_normal"))
        space = info.get("normal_space")
        input_plug = info.get("input_plug")
        legacy = bool(info.get("legacy"))

        if source_renderer == target_renderer:
            if (input_plug or legacy) and not target_config.get_maya_attr("normal_bump"):
                findings.append(PreviewFinding(
                    code="normal_target_mapping_missing",
                    severity=SEVERITY_WARNING,
                    message=(f"Target material has no normal/bump input; the "
                             f"existing bump/normal connection will be skipped"),
                    channel="normal_bump",
                    nodes=[source_mat],
                    suggestion="Choose a target with a normal/bump mapping.",
                ))
        else:
            tgt_cfg = self.config.get_bump_normal_config(target_renderer)
            target_mapping = None
            if tgt_cfg:
                target_mapping = tgt_cfg.normal if is_normal else tgt_cfg.bump
            if not target_mapping:
                if input_plug or legacy:
                    mode = "normal" if is_normal else "bump"
                    findings.append(PreviewFinding(
                        code="normal_target_mapping_missing",
                        severity=SEVERITY_WARNING,
                        message=(f"Target renderer '{target_renderer}' has no "
                                 f"{mode} mapping; the connection will be skipped"),
                        channel="normal_bump",
                        nodes=[n for n in (info.get("node"), source_mat) if n],
                        suggestion=("Choose a target with a bump/normal mapping or "
                                    "remove the source bump/normal connection."),
                    ))
            elif is_normal and space == "object":
                supported = target_mapping.supported_spaces
                if not supported or "object" not in supported:
                    findings.append(PreviewFinding(
                        code="normal_space_unsupported",
                        severity=SEVERITY_WARNING,
                        message=(f"{target_renderer}: object-space normal not "
                                 f"representable on this target; its default "
                                 f"normal space is used"),
                        channel="normal_bump",
                        nodes=[n for n in (info.get("node"), source_mat) if n],
                        suggestion=("Convert the normal map to tangent space or "
                                    "choose a target with an object-space switch."),
                    ))

        return {
            "present": True,
            "scale": info["scale"],
            "is_normal": is_normal,
            "space": space,
            "input_plug": input_plug,
            "node": info.get("node"),
            "uuid": info.get("uuid"),
            "node_type": info.get("node_type"),
            "legacy": legacy,
        }

    # ------------------------------------------------------------------ #
    # Material / report analysis
    # ------------------------------------------------------------------ #

    def _blocked_item(self, material, target, code, message, nodes=None,
                      suggestion=""):
        item = MaterialPreview(
            material=material,
            target=target,
            status=STATUS_BLOCKED,
            summary=message,
        )
        item.reasons.append(PreviewFinding(
            code=code,
            severity=SEVERITY_BLOCKED,
            message=message,
            nodes=list(nodes or [material]),
            suggestion=suggestion,
        ))
        return item

    def analyze_material(self, material, target_node_type):
        target = target_node_type or ""
        findings = []
        switches = {}
        state = {"target": target}

        try:
            source_type = self._node_type(material)
        except Exception as exc:
            self.log.debug(f"Could not identify source node {material}: {exc}",
                           source=_SOURCE)
            return self._blocked_item(
                material, target, "source_type_failed",
                f"Failed to identify source material type: {exc}",
                nodes=[material],
                suggestion="Verify the node exists and retry preview.")
        source_uuid = self._node_uuid(material)
        if source_type == target:
            item = MaterialPreview(
                material=material,
                uuid=source_uuid or "",
                source_type=source_type,
                target=target,
                status=STATUS_SKIPPED,
                reasons=[PreviewFinding(
                    code="already_target",
                    severity=SEVERITY_SKIP,
                    message=(f"Already {self.config.get_display_name(target)}"),
                    nodes=[material],
                )],
                summary=f"Already {self.config.get_display_name(target)}",
            )
            item.state = {
                "source_type": source_type,
                "source_uuid": source_uuid,
                "target": target,
            }
            return item

        target_config = self.config.get_material_config(target)
        if not target_config:
            return self._blocked_item(
                material, target, "missing_target_config",
                f"Unknown target material type: {target}",
                nodes=[material],
                suggestion="Choose another target material.")
        source_config = self.config.get_material_config(source_type)
        if not source_config:
            return self._blocked_item(
                material, target, "unknown_source_material",
                f"Unknown source material type: {source_type}",
                nodes=[material],
                suggestion="Choose a supported source material.")

        state["source_type"] = source_type
        state["source_uuid"] = source_uuid
        state["switches"] = switches

        item = MaterialPreview(
            material=material,
            uuid=source_uuid or "",
            source_type=source_type,
            target=target,
        )
        if not source_uuid:
            findings.append(PreviewFinding(
                code="identity_unverified",
                severity=SEVERITY_WARNING,
                message=(f"Could not read UUID for {material}; the source node "
                         f"cannot be revalidated before execution"),
                nodes=[material],
                suggestion="Reopen the scene or check the node identity before converting.",
            ))

        source_renderer = self.config.get_renderer_name(source_type)
        target_renderer = self.config.get_renderer_name(target)

        # Plugin availability: query only, never load.
        plugin_states = {}
        for role, cfg, display_role in (
                ("source", source_config, "Source"),
                ("target", target_config, "Target")):
            if not cfg.plugin:
                continue
            plugin_state, detail = self._plugin_state(cfg.plugin)
            plugin_states[role] = {
                "plugin": cfg.plugin,
                "state": plugin_state,
            }
            if role == "target":
                if plugin_state == PLUGIN_UNAVAILABLE:
                    findings.append(PreviewFinding(
                        code="target_plugin_unavailable",
                        severity=SEVERITY_BLOCKED,
                        message=(f"Target plugin '{cfg.plugin}' is not available"
                                 + (f": {detail}" if detail else "")),
                        nodes=[material],
                        suggestion=("Install the renderer plugin or choose another "
                                    "target material."),
                    ))
                elif plugin_state == PLUGIN_NOT_LOADED:
                    findings.append(PreviewFinding(
                        code="target_plugin_not_loaded",
                        severity=SEVERITY_WARNING,
                        message=(f"Target plugin '{cfg.plugin}' is not loaded; "
                                 f"preview did not load it and cannot verify node "
                                 f"creation"),
                        nodes=[material],
                        suggestion=(f"Load the '{cfg.plugin}' plugin before "
                                    f"converting."),
                    ))
                elif plugin_state == PLUGIN_UNDETERMINED:
                    findings.append(PreviewFinding(
                        code="target_plugin_undetermined",
                        severity=SEVERITY_WARNING,
                        message=(f"Could not determine target plugin "
                                 f"'{cfg.plugin}' availability: "
                                 f"{detail or 'unknown query failure'}"),
                        nodes=[material],
                        suggestion="Verify the target renderer plugin manually.",
                    ))
            else:
                if plugin_state in (PLUGIN_UNAVAILABLE, PLUGIN_NOT_LOADED,
                                    PLUGIN_UNDETERMINED):
                    findings.append(PreviewFinding(
                        code="source_plugin_unverified",
                        severity=SEVERITY_WARNING,
                        message=(f"Source plugin '{cfg.plugin}' state is "
                                 f"{plugin_state}"
                                 + (f": {detail}" if detail else "")),
                        nodes=[material],
                        suggestion="Verify the source renderer plugin state.",
                    ))
        if plugin_states:
            state["plugins"] = plugin_states

        # Shading engines, wiring snapshot and lock checks.
        sgs, sgs_ok = self._list_sgs(material, source_config.material_output)
        item.sgs = list(sgs)
        if not sgs_ok:
            findings.append(PreviewFinding(
                code="sg_enumeration_failed",
                severity=SEVERITY_BLOCKED,
                message=(f"Failed to enumerate shading engines for {material}"),
                nodes=[material],
                suggestion="Fix the scene read error and preview again.",
            ))
        elif not sgs:
            findings.append(PreviewFinding(
                code="no_shading_engine",
                severity=SEVERITY_WARNING,
                message=(f"{material} has no shading engine; the converted "
                         f"material will not be assigned automatically"),
                nodes=[material],
                suggestion=("Assign the source material to a shading engine if the "
                            "converted material should replace it in the scene."),
            ))

        sg_state = []
        if sgs_ok:
            for sg in sgs:
                entry = {
                    "name": sg,
                    "uuid": self._node_uuid(sg),
                    "surface": None,
                    "displacement": None,
                    "surface_locked": None,
                    "displacement_locked": None,
                }
                for key, attr_name in (("surface", "surfaceShader"),
                                       ("displacement", "displacementShader")):
                    plug = f"{sg}.{attr_name}"
                    try:
                        conns = self.cmds.listConnections(
                            plug, source=True, destination=False,
                            plugs=True) or []
                    except Exception as exc:
                        self.log.debug(f"Could not read {plug} for SG snapshot: {exc}",
                                       source=_SOURCE)
                        findings.append(PreviewFinding(
                            code="sg_snapshot_unreadable",
                            severity=SEVERITY_BLOCKED,
                            message=(f"Could not read {plug} for the wiring "
                                     f"snapshot: {exc}"),
                            nodes=[sg],
                            suggestion=("Fix the shading engine read error and "
                                        "preview again."),
                        ))
                        entry[f"{key}_unreadable"] = True
                        entry[key] = None
                    else:
                        entry[key] = conns[0] if conns else None
                    # Only a connected cross-renderer displacement can require
                    # a write to this slot. A locked unused slot is harmless.
                    if key == "displacement" and (
                            not entry[key] or source_renderer == target_renderer):
                        continue
                    locked = self._is_locked(plug)
                    entry[f"{key}_locked"] = locked
                    if locked is None:
                        findings.append(PreviewFinding(
                            code="sg_lock_unverified",
                            severity=SEVERITY_WARNING,
                            message=(f"Could not verify lock state of {plug}"),
                            nodes=[sg],
                            suggestion="Verify the shading engine wiring is writable.",
                        ))
                    elif locked:
                        findings.append(PreviewFinding(
                            code="sg_wiring_locked",
                            severity=SEVERITY_BLOCKED,
                            message=(f"{plug} is locked and cannot be rewired"),
                            nodes=[sg],
                            suggestion=("Unlock the shading engine plug and "
                                        "preview again."),
                        ))
                sg_state.append(entry)
        sg_state.sort(key=lambda entry: entry["name"])
        state["sgs"] = sg_state

        # Channels, unmapped connections, color correction chains.
        attr_info = self._collect_source_attrs(material, source_config)
        weight_rules = resolve_weight_rules(
            source_config, target_config,
            self.config.get_color_weight_pairs())
        limit_notices = resolve_limitations(source_config, target_config)

        consumed_weights = folded_weight_keys(weight_rules)
        for rule in weight_rules:
            if rule.direction != INDEPENDENT_TO_FOLDED:
                continue
            color_data = attr_info.get(rule.source_color)
            if not color_data or not color_data.get("connection"):
                continue
            weight_data = attr_info.get(rule.source_weight)
            if weight_data and weight_data.get("connection"):
                continue
            plug = f"{material}.{rule.source_weight}"
            if not self.cmds.objExists(plug):
                continue
            value, ok = self._read_switch(switches, plug, findings, rule.weight)
            if ok and value == 0:
                # A static zero weight makes the folded color constant black;
                # it cannot drive CC conversion or a texture luminance change.
                del attr_info[rule.source_color]

        for notice in limit_notices:
            weight_attr = source_config.get_maya_attr(notice.active_when)
            if not weight_attr:
                continue
            entry = attr_info.get(weight_attr)
            if entry and entry.get("connection"):
                continue
            plug = f"{material}.{weight_attr}"
            if not self.cmds.objExists(plug):
                continue
            value, ok = self._read_switch(switches, plug, findings, notice.active_when)
            attr_info[weight_attr] = {"value": value if ok else None}

        active_limits, inactive_limits = classify_limitations(
            limit_notices, source_config, attr_info)
        for notice in active_limits:
            if limitation_connected(notice, source_config, attr_info):
                # _analyze_chains keeps the per-channel warning with the real
                # plug/nodes; avoid a duplicate limitation warning.
                continue
            findings.append(PreviewFinding(
                code="channel_limit",
                severity=SEVERITY_WARNING,
                channel=notice.channel,
                message=notice.text,
                nodes=[material],
                suggestion=(f"Review the {notice.channel} settings after "
                            f"conversion."),
            ))
        state["channel_limit_notices"] = [n.text for n in inactive_limits]

        channels_state, cc_topology = self._analyze_chains(
            material, source_config, target_config, source_renderer,
            target_renderer, attr_info, findings, consumed_weights)
        state["channels"] = channels_state
        state["cc_topology"] = cc_topology
        item.channels = sorted(
            common_attr for common_attr, data in channels_state.items()
            if data.get("plug")
        )

        # Inversion decisions.
        self._resolve_inverted_attrs(
            material, source_config, target_config, switches, findings)
        state["switches"] = switches

        # Shared texture / Alpha Is Luminance changes.
        alpha_state = self._analyze_alpha(
            material, source_config, target_config, target_renderer,
            attr_info, findings, consumed_weights)
        state["alpha_targets"] = alpha_state["targets"]
        state["shared_topology"] = alpha_state["shared_topology"]

        # Bump / normal mode and space.
        state["normal"] = self._analyze_normal(
            material, source_config, target_config, source_renderer,
            target_renderer, switches, findings)
        state["switches"] = switches

        unverified = [
            "Target node attributes, prerequisite writes, and final wiring are "
            "not created or verified by the read-only preview.",
        ]
        if target_config.get_prerequisites():
            unverified.append(
                "Target prerequisites are declared in config and cannot be "
                "verified without creating the target material.")

        blocked = [f for f in findings if f.severity == SEVERITY_BLOCKED]
        warnings = [f for f in findings if f.severity == SEVERITY_WARNING]
        if blocked:
            status = STATUS_BLOCKED
        elif warnings:
            status = STATUS_WARNING
        else:
            status = STATUS_READY

        ordered = blocked + warnings
        if status == STATUS_READY:
            sg_count = len(item.sgs)
            summary = f"{sg_count} SG" if sg_count == 1 else f"{sg_count} SGs"
        else:
            summary = ordered[0].message
            if len(ordered) > 1:
                summary += f" (+{len(ordered) - 1} more)"

        item.status = status
        item.reasons = ordered
        item.summary = summary
        item.unverified = unverified
        item.state = state
        return item

    def _log_dry_run_material(self, report, item):
        # The first row is also the navigation anchor. Additional findings
        # keep their own severity and node links, even for blocked materials.
        context = dict(material=item.material, target=report.target,
                       run_id=report.run_id, status=item.status)
        for index, finding in enumerate(item.reasons or [None]):
            level = _DRY_RUN_LEVELS.get(item.status, "info")
            message = item.summary or "No issues found"
            nodes = [item.material]
            detail = {}
            if finding:
                if index:
                    level = {SEVERITY_BLOCKED: "error", SEVERITY_WARNING: "warn",
                             SEVERITY_SKIP: "skip"}.get(finding.severity, "info")
                message = finding.message
                if finding.channel:
                    message = f"{finding.channel}: {message}"
                if finding.suggestion:
                    message += f" | {finding.suggestion}"
                detail = dict(code=finding.code, channel=finding.channel,
                              severity=finding.severity)
                message += f" [{finding.code}]"
                nodes.extend(finding.nodes or ())
            label = item.status if not index else finding.severity.capitalize()
            self.log.log(
                level, f"{label}: {item.material} - {message}",
                source=DRY_RUN_SOURCE, nodes=tuple(dict.fromkeys(nodes)),
                event="finding" if index else "material", **context, **detail)

    def preview(self, materials, target_node_type):
        report = ConversionPreviewReport(target=target_node_type or "")
        material_list = list(dict.fromkeys(materials or ()))
        self.log.info(
            f"Preview started: {len(material_list)} material(s) -> {report.target}",
            source=DRY_RUN_SOURCE,
            run_id=report.run_id,
            target=report.target,
            event="start",
            material_count=len(material_list),
        )
        report.scene_signature = self._scene_signature()
        for material in material_list:
            try:
                item = self.analyze_material(material, target_node_type)
            except Exception as exc:
                self.log.debug(f"Preview analysis raised {type(exc).__name__} on {material}",
                               source=_SOURCE, nodes=(material,))
                item = self._blocked_item(
                    material, target_node_type or "", "preview_check_failed",
                    f"Preview check failed: {exc}",
                    nodes=[material],
                    suggestion="Fix the scene read error and preview again.")
            report.materials.append(item)
            self._log_dry_run_material(report, item)
        notices = {}
        for item in report.materials:
            for notice in item.state.get("channel_limit_notices", ()):
                notices.setdefault(notice, None)
        for notice in notices:
            self.log.info(notice, source=DRY_RUN_SOURCE, run_id=report.run_id,
                          target=report.target, event="channel_limit")
        summary = report.summary()
        self.log.info(
            "Preview summary: "
            f"{summary['ready']} ready, {summary['warning']} warning, "
            f"{summary['blocked']} blocked, {summary['skipped']} skipped; "
            f"{summary['issues']} issue(s)",
            source=DRY_RUN_SOURCE,
            run_id=report.run_id,
            target=report.target,
            event="summary",
            total=summary["total"],
            ready=summary["ready"],
            warning=summary["warning"],
            blocked=summary["blocked"],
            skipped=summary["skipped"],
            issues=summary["issues"],
        )
        return report


def revalidate_preview_material(report, material, target_node_type=None,
                                config=None, cmds_module=None, logger=None):
    """Re-check one previewed material immediately before conversion.

    Returns ``RevalidationResult(ok=True)`` only when the source identity
    (UUID), slots, key switches, shading engine wiring, normal/CC topology and
    shared texture relationships still match the preview and no new risk was
    introduced.
    """
    log = logger or get_logger()
    target = target_node_type if target_node_type is not None else getattr(report, "target", "")
    if report is None:
        return RevalidationResult(False, "preview report is missing")
    entry = report.get(material)
    if entry is None:
        return RevalidationResult(
            False, f"material '{material}' was not part of the preview report")
    if report.target != target:
        return RevalidationResult(
            False,
            f"target changed from '{report.target}' to '{target}' since preview")
    if entry.status == STATUS_SKIPPED:
        message = entry.reasons[0].message if entry.reasons else "skipped in preview"
        return RevalidationResult(
            False, f"preview marked material Skipped: {message}",
            status=entry.status, findings=list(entry.reasons))
    if entry.status == STATUS_BLOCKED:
        message = entry.reasons[0].message if entry.reasons else "blocked in preview"
        return RevalidationResult(
            False, f"preview marked material Blocked: {message}",
            status=entry.status, findings=list(entry.reasons))

    previewer = ConversionPreviewer(
        config=config, cmds_module=cmds_module, logger=log)
    current_scene = previewer._scene_signature()
    if "error" in current_scene or "error" in report.scene_signature:
        return RevalidationResult(False, "could not verify scene identity",
                                  status=STATUS_BLOCKED)
    if (report.scene_signature
            and _freeze(current_scene) != _freeze(report.scene_signature)):
        log.warn(f"Preview is invalid for {material}: scene changed since preview",
                 source=_SOURCE, nodes=(material,))
        return RevalidationResult(
            False, "scene changed since preview", status=STATUS_BLOCKED)

    try:
        exists = bool(previewer.cmds.objExists(material))
    except Exception as exc:
        log.warn(f"Revalidation could not check source node {material}: {exc}",
                 source=_SOURCE, nodes=(material,))
        return RevalidationResult(
            False, f"revalidation check failed: could not query source node: {exc}",
            status=STATUS_BLOCKED)
    if not exists:
        return RevalidationResult(
            False, f"source node '{material}' no longer exists",
            status=STATUS_BLOCKED)
    try:
        current_type = previewer._node_type(material)
    except Exception as exc:
        log.warn(f"Revalidation could not identify source node {material}: {exc}",
                 source=_SOURCE, nodes=(material,))
        return RevalidationResult(
            False, f"revalidation check failed: could not identify source node: {exc}",
            status=STATUS_BLOCKED)
    current_uuid = previewer._node_uuid(material)
    if current_type != entry.source_type:
        return RevalidationResult(
            False,
            f"source node type changed from '{entry.source_type}' to "
            f"'{current_type}' since preview",
            status=STATUS_BLOCKED)
    if not entry.uuid:
        return RevalidationResult(
            False,
            f"source node '{material}' UUID was unavailable in preview; "
            f"identity cannot be verified",
            status=STATUS_BLOCKED)
    if not current_uuid:
        return RevalidationResult(
            False,
            f"could not read UUID for source node '{material}' during revalidation",
            status=STATUS_BLOCKED)
    if current_uuid != entry.uuid:
        return RevalidationResult(
            False,
            f"source node '{material}' was replaced (UUID changed from "
            f"{entry.uuid} to {current_uuid})",
            status=STATUS_BLOCKED)

    try:
        fresh = previewer.analyze_material(material, target)
    except Exception as exc:
        log.warn(f"Revalidation check failed for {material}: {exc}",
                 source=_SOURCE, nodes=(material,))
        return RevalidationResult(
            False, f"revalidation check failed: {exc}",
            status=STATUS_BLOCKED)

    if fresh.status == STATUS_BLOCKED:
        message = fresh.blocked_reasons[0].message if fresh.blocked_reasons else "blocked"
        log.warn(f"Preview revalidation failed for {material}: {message}",
                 source=_SOURCE, nodes=(material,))
        return RevalidationResult(
            False, f"new blocking issue: {message}",
            status=STATUS_BLOCKED, findings=list(fresh.reasons))

    old_signatures = {finding.signature() for finding in entry.reasons}
    new_findings = [
        finding for finding in fresh.reasons
        if (finding.severity in (SEVERITY_WARNING, SEVERITY_BLOCKED)
            and finding.signature() not in old_signatures)
    ]
    if new_findings:
        message = new_findings[0].message
        if len(new_findings) > 1:
            message += f" (+{len(new_findings) - 1} more)"
        log.warn(f"New preview risk for {material}: {message}",
                 source=_SOURCE, nodes=(material,))
        return RevalidationResult(
            False, f"new risk detected: {message}",
            status=fresh.status, findings=list(fresh.reasons))

    old_state = entry.state or {}
    new_state = fresh.state or {}
    old_normal = old_state.get("normal") or {}
    new_normal = new_state.get("normal") or {}
    if (old_normal.get("present") and new_normal.get("present")
            and old_normal.get("uuid") == new_normal.get("uuid")
            and old_normal.get("scale") != new_normal.get("scale")):
        message = "normal/bump scale changed since preview"
        old_scale, new_scale = old_normal.get("scale"), new_normal.get("scale")
        if old_scale is not None and new_scale is not None:
            message += f" ({old_scale:.7g} -> {new_scale:.7g})"
        log.warn(f"Preview revalidation failed for {material}: {message}",
                 source=_SOURCE, nodes=(material,))
        return RevalidationResult(False, message, status=fresh.status,
                                  findings=list(fresh.reasons))
    checks = (
        ("sgs", "shading engine wiring changed since preview"),
        ("switches", "key switch values changed since preview"),
        ("channels", "source channel connections changed since preview"),
        ("cc_topology", "color correction topology changed since preview"),
        ("alpha_targets", "shared texture state changed since preview"),
        ("shared_topology", "shared texture topology changed since preview"),
        ("normal", "normal/bump topology changed since preview"),
    )
    for key, message in checks:
        if _freeze(old_state.get(key)) != _freeze(new_state.get(key)):
            log.warn(f"Preview revalidation failed for {material}: {message}",
                     source=_SOURCE, nodes=(material,))
            return RevalidationResult(
                False, message, status=fresh.status, findings=list(fresh.reasons))

    return RevalidationResult(
        True, "", status=fresh.status, findings=list(fresh.reasons))


def build_preview(materials, target_node_type, config=None, cmds_module=None,
                  logger=None):
    """Convenience wrapper used by tests and the converter."""
    previewer = ConversionPreviewer(
        config=config, cmds_module=cmds_module, logger=logger)
    return previewer.preview(materials, target_node_type)
