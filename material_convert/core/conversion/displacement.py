import maya.cmds as cmds

from dataclasses import dataclass, field

from ..logger import get_logger
from .results import TransferOutcome

_SOURCE = "DisplacementConverter"
_DEFAULT_DISPLACEMENT_SLOT = "displacementShader"

#: Generic output attributes tried after the configured one (Redshift
#: ``RedshiftDisplacement`` exposes ``out``, native nodes ``outDisplacement``).
_OUTPUT_FALLBACKS = ("outDisplacement", "out", "outColor")


@dataclass
class DisplacementPlan:
    """Nodes prepared for one material, not yet committed to any shading engine.

    Splitting preparation from commit is what makes the shading-engine part of a
    conversion transactional: nothing in the scene changes until every prepared
    node exists with a usable output and a valid texture input.  ``entries`` holds
    ``{"sg", "node", "output"}`` records for the commit pass.  ``slots`` stores
    the resolved destination slot per SG; ``source_slots`` / ``source_nodes``
    remember the old displacement connection for cleanup, and ``applied_slots``
    records which ``(sg, slot)`` pairs the commit touched for rollback.
    """

    ok: bool = True
    entries: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    critical: list = field(default_factory=list)
    skipped: int = 0
    slots: dict = field(default_factory=dict)
    source_slots: dict = field(default_factory=dict)
    source_nodes: dict = field(default_factory=dict)
    applied_slots: list = field(default_factory=list)

    def __bool__(self):
        return bool(self.ok)


class DisplacementConverter:

    def __init__(self, config, utils, logger=None):
        self.config = config
        self.utils = utils
        self.log = logger or get_logger()

    def convert(self, source_mat, target_mat, source_config, target_config,
                target_renderer, sgs=None, source_renderer=None):
        """Convert displacement for every shading engine fed by *source_mat*.

        Convenience entry point for tests / single-SG callers.  It does **not**
        participate in the shading-engine transaction (no snapshot/rollback);
        the production path uses :meth:`prepare` + :meth:`apply` through
        ``MaterialConverter`` so displacement commits with the surface as one
        transaction.

        Displacement lives on the shading engine, so a material bound to several
        SGs must be converted per SG.  SGs that share the same source
        displacement (same texture plug + scale) reuse a single target
        displacement node instead of duplicating networks.

        Returns a :class:`core.conversion.results.TransferOutcome`: ``ok`` False when a node
        could not be created/connected or a source plug could not be read;
        ``issues`` carries non-critical degradation (e.g. a scale value that
        could not be written, or a valid source displacement left unconverted).
        """
        plan = self.prepare(source_mat, target_mat, source_config, target_config,
                            target_renderer, sgs, source_renderer=source_renderer)
        if not plan.ok:
            return TransferOutcome(
                ok=False, issues=list(plan.issues), critical=list(plan.critical))

        failures = self.apply(plan)
        outcome = TransferOutcome(ok=not failures, issues=list(plan.issues))
        outcome.critical.extend(item["reason"] for item in failures)
        return outcome

    def prepare(self, source_mat, target_mat, source_config, target_config,
                target_renderer, sgs=None, source_renderer=None):
        """Create and validate displacement nodes without touching any SG."""
        plan = DisplacementPlan()
        sgs = list(sgs or [])
        if not sgs:
            self.log.skip(f"No shading engine found for {source_mat}; displacement skipped",
                          source=_SOURCE, nodes=(source_mat,))
            return plan

        effective_source_renderer = self._source_renderer(
            source_renderer, source_config)
        _src_surface_slot, src_disp_pref = self._renderer_slots(
            effective_source_renderer)
        _tgt_surface_slot, tgt_disp_pref = self._renderer_slots(
            target_renderer)

        disp_type = target_config.displacement_node_type
        disp_in = target_config.displacement_texture
        if not disp_type or not disp_in:
            self._report_unhandled_displacements(
                plan, source_mat, sgs, source_config, src_disp_pref,
                "target material has no displacement configuration")
            self.log.skip("Target material has no displacement configuration", source=_SOURCE)
            return plan

        is_real_type = disp_type not in ("", "displacementShader")
        if not is_real_type and source_config.displacement_node_type == "displacementShader":
            self._report_native_slot_mismatch(
                plan, source_mat, sgs, source_config, src_disp_pref, tgt_disp_pref)
            self.log.skip("Source and target both use native displacementShader; nothing to convert",
                          source=_SOURCE)
            return plan

        renderer_short = self.config.get_renderer_short_name(target_renderer)
        disp_by_source = {}
        converted = 0
        skipped = 0
        failed = 0
        target_slots = {}

        for sg in sgs:
            source_slot = self._resolve_node_slot(
                sg, src_disp_pref, _DEFAULT_DISPLACEMENT_SLOT)
            target_slot = self._resolve_node_slot(
                sg, tgt_disp_pref, _DEFAULT_DISPLACEMENT_SLOT)
            target_slots[sg] = target_slot

            data, read_ok = self._collect(
                source_mat, sg, source_config,
                source_disp_slot=source_slot,
                fallback_disp_slot=_DEFAULT_DISPLACEMENT_SLOT)
            if not read_ok:
                failed += 1
                plan.ok = False
                plan.critical.append(
                    f"{sg}: failed to read source displacement data; "
                    f"refusing to create a partial node")
                continue
            if not data:
                self.log.skip(f"No source displacement data for {source_mat} on {sg}",
                              source=_SOURCE, nodes=(source_mat, sg))
                skipped += 1
                continue

            plan.issues.extend(data.get("issues", []))

            if not data.get("texture_plug"):
                # A source displacement node without a texture has no faithful
                # target counterpart: creating an empty displacement node and
                # binding it to the SG would silently drop the original network.
                self.log.skip(
                    f"Source displacement on {sg} has no texture input; skipped",
                    source=_SOURCE, nodes=(source_mat, sg))
                skipped += 1
                continue

            patterns = getattr(self.config, "incompatible_patterns", None)
            native = patterns(target_renderer) if patterns else ()
            if isinstance(native, (set, frozenset)) and native:
                upstream = data["texture_plug"].split(".", 1)[0]
                try:
                    history = cmds.listHistory(upstream, pruneDagObjects=True) or []
                    if any(cmds.nodeType(n) in native for n in [upstream] + history):
                        message = f"{sg}: native displacement pattern cannot be transferred safely"
                        self.log.warn(message, source=_SOURCE, nodes=(sg, upstream))
                        plan.issues.append(message)
                        skipped += 1
                        continue
                except Exception as exc:
                    self.log.error(f"Failed to inspect {upstream}: {exc}", source=_SOURCE, nodes=(sg,))
                    plan.ok = False
                    plan.critical.append(f"{sg}: cannot verify displacement history")
                    failed += 1
                    continue
            existing_plug, read_ok = self._read_slot_plug(sg, target_slot)
            if not read_ok:
                failed += 1
                plan.ok = False
                plan.critical.append(
                    f"{sg}: failed to inspect existing connection on {sg}.{target_slot}; "
                    f"refusing to overwrite an unknown network")
                continue
            source_node = data.get("source_node")
            if existing_plug:
                existing_node = self._plug_node(existing_plug)
                if not isinstance(source_node, str) or existing_node != source_node:
                    failed += 1
                    plan.ok = False
                    plan.critical.append(
                        f"{sg}: refusing to overwrite {sg}.{target_slot}: "
                        f"connected to unrelated node {existing_node}")
                    continue

            key = (data.get("texture_plug"), data.get("scale"))
            entry = disp_by_source.get(key)
            if entry is None:
                base_name = f"{source_mat}_{renderer_short}Disp"
                node, node_issues, critical_reason = self._create_node(
                    disp_type, disp_in, target_config.displacement_scale,
                    base_name, data, source_mat,
                )
                plan.issues.extend(node_issues)
                if critical_reason:
                    failed += 1
                    plan.ok = False
                    plan.critical.append(f"{sg}: {critical_reason}")
                    continue

                output = self._pick_output(node, target_config.displacement_output)
                if not output:
                    failed += 1
                    plan.ok = False
                    plan.critical.append(
                        f"{sg}: no usable displacement output attribute found on {node}")
                    continue

                entry = {"node": node, "output": output}
                disp_by_source[key] = entry
            else:
                self.log.debug(
                    f"Reusing shared displacement node {entry['node']} for {sg}",
                    source=_SOURCE,
                    nodes=(entry["node"], sg),
                    event="displacement",
                    details={
                        "category": "displacement",
                        "action": "reuse",
                        "node": entry["node"],
                        "sg": sg,
                        "shared": True,
                        "impact": "Shared source displacement reused one target node across shading engines.",
                    },
                )

            plan.entries.append({"sg": sg, "node": entry["node"], "output": entry["output"]})
            plan.slots[sg] = target_slot
            if isinstance(data.get("source_slot"), str):
                plan.source_slots[sg] = data["source_slot"]
            if isinstance(source_node, str) and source_node:
                plan.source_nodes[sg] = source_node
            converted += 1

        plan.skipped = skipped
        self.log.info(
            f"Displacement prepared for {source_mat}: {converted} shading engine(s) "
            f"ready, {skipped} skipped, {failed} failed",
            source=_SOURCE,
            nodes=(source_mat,),
            event="displacement_prepare",
            details={
                "material": source_mat,
                "converted": converted,
                "skipped": skipped,
                "failed": failed,
                "target_renderer": target_renderer,
            },
        )
        return plan

    def apply(self, plan):
        """Commit a prepared plan; returns a list of ``{"sg", "reason"}`` failures."""
        failures = []
        if isinstance(getattr(plan, "applied_slots", None), list):
            plan.applied_slots.clear()
        plan_slots = getattr(plan, "slots", None)
        if not isinstance(plan_slots, dict):
            plan_slots = {}
        source_slots = getattr(plan, "source_slots", None)
        if not isinstance(source_slots, dict):
            source_slots = {}
        source_nodes = getattr(plan, "source_nodes", None)
        if not isinstance(source_nodes, dict):
            source_nodes = {}
        for entry in plan.entries:
            sg = entry["sg"]
            node = entry["node"]
            attr = entry["output"]
            slot = plan_slots.get(sg, _DEFAULT_DISPLACEMENT_SLOT)
            if not isinstance(slot, str) or not slot:
                slot = _DEFAULT_DISPLACEMENT_SLOT
            try:
                cmds.connectAttr(f"{node}.{attr}", f"{sg}.{slot}", force=True)
                if isinstance(getattr(plan, "applied_slots", None), list):
                    plan.applied_slots.append((sg, slot))
                self.log.info(
                    f"Connected displacement {node}.{attr} -> {sg}.{slot}",
                    source=_SOURCE,
                    nodes=(node, sg),
                    event="displacement",
                    details={
                        "category": "displacement",
                        "action": "commit",
                        "node": node,
                        "sg": sg,
                        "slot": slot,
                        "output": attr,
                        "plug": f"{sg}.{slot}",
                    },
                )
            except Exception as exc:
                reason = f"failed to connect {node}.{attr} -> {sg}.{slot}: {exc}"
                self.log.error(
                    reason,
                    source=_SOURCE,
                    nodes=(node, sg),
                    event="diagnostic",
                    details={
                        "reason_code": "displacement_commit_failed",
                        "critical": True,
                        "channel": "displacement",
                        "node": node,
                        "sg": sg,
                        "slot": slot,
                        "detail": reason,
                    },
                )
                failures.append({"sg": sg, "reason": reason})
                continue

            source_slot = source_slots.get(sg)
            source_node = source_nodes.get(sg)
            if not (isinstance(source_slot, str) and source_slot
                    and source_slot != slot
                    and isinstance(source_node, str) and source_node):
                continue
            try:
                conns = cmds.listConnections(
                    f"{sg}.{source_slot}", source=True, destination=False,
                    plugs=True) or []
            except Exception as exc:
                reason = (
                    f"failed to query old displacement connection on "
                    f"{sg}.{source_slot}: {exc}")
                self.log.error(
                    reason,
                    source=_SOURCE,
                    nodes=(source_node, sg),
                    event="diagnostic",
                    details={
                        "reason_code": "displacement_disconnect_failed",
                        "critical": True,
                        "channel": "displacement",
                        "node": source_node,
                        "sg": sg,
                        "slot": source_slot,
                        "detail": reason,
                    },
                )
                failures.append({"sg": sg, "reason": reason})
                continue
            owned = [
                plug for plug in conns if self._plug_node(plug) == source_node
            ]
            if not owned:
                continue
            try:
                for plug in owned:
                    cmds.disconnectAttr(plug, f"{sg}.{source_slot}")
                    if isinstance(getattr(plan, "applied_slots", None), list):
                        plan.applied_slots.append((sg, source_slot))
                    self.log.info(
                        f"Disconnected old displacement {plug} -> {sg}.{source_slot}",
                        source=_SOURCE,
                        nodes=(source_node, sg),
                        event="displacement",
                        details={
                            "category": "displacement",
                            "action": "replace",
                            "node": source_node,
                            "sg": sg,
                            "slot": source_slot,
                            "old_plug": plug,
                        },
                    )
            except Exception as exc:
                reason = (
                    f"failed to disconnect old displacement on "
                    f"{sg}.{source_slot}: {exc}")
                self.log.error(
                    reason,
                    source=_SOURCE,
                    nodes=(source_node, sg),
                    event="diagnostic",
                    details={
                        "reason_code": "displacement_disconnect_failed",
                        "critical": True,
                        "channel": "displacement",
                        "node": source_node,
                        "sg": sg,
                        "slot": source_slot,
                        "detail": reason,
                    },
                )
                failures.append({"sg": sg, "reason": reason})
        return failures

    def _renderer_slots(self, renderer):
        """Return ``(surface_slot, displacement_slot)`` from the config."""
        defaults = ("surfaceShader", _DEFAULT_DISPLACEMENT_SLOT)
        getter = getattr(self.config, "get_renderer_slots", None)
        if not callable(getter):
            return defaults
        try:
            slots = getter(renderer)
        except Exception as exc:
            self.log.warn(
                f"Failed to resolve shading engine slots for renderer {renderer!r}: {exc}; "
                f"using standard slots",
                source=_SOURCE,
            )
            return defaults
        if (isinstance(slots, (tuple, list)) and len(slots) == 2
                and all(isinstance(slot, str) and slot for slot in slots)):
            return (slots[0], slots[1])
        self.log.debug(
            f"Renderer {renderer!r} returned invalid shading engine slots {slots!r}; "
            f"using standard slots",
            source=_SOURCE,
        )
        return defaults

    @staticmethod
    def _source_renderer(source_renderer, source_config):
        if isinstance(source_renderer, str) and source_renderer:
            return source_renderer
        renderer = getattr(source_config, "renderer", None)
        return renderer if isinstance(renderer, str) and renderer else None

    def _slot_exists(self, node, slot):
        if slot == _DEFAULT_DISPLACEMENT_SLOT:
            return True
        obj_exists = getattr(cmds, "objExists", None)
        if not callable(obj_exists):
            self.log.debug(
                f"Cannot query existence of {node}.{slot}; falling back to standard slot",
                source=_SOURCE, nodes=(node,),
            )
            return False
        plug = f"{node}.{slot}"
        try:
            return bool(obj_exists(plug))
        except Exception as exc:
            self.log.warn(
                f"Failed to query {plug}: {exc}; falling back to standard slot",
                source=_SOURCE, nodes=(node,),
            )
            return False

    def _resolve_node_slot(self, node, preferred, standard):
        if not isinstance(preferred, str) or not preferred:
            return standard
        if preferred == standard or self._slot_exists(node, preferred):
            return preferred
        self.log.debug(
            f"{node} has no {preferred} slot; falling back to {standard}",
            source=_SOURCE, nodes=(node,),
        )
        return standard

    def _plug_node(self, plug):
        if not plug:
            return ""
        return self.utils.node_name_from_plug(plug)

    def _read_slot_plug(self, sg, slot):
        """``(upstream_plug_or_None, ok)`` for one SG slot."""
        try:
            conns = cmds.listConnections(
                f"{sg}.{slot}", source=True, destination=False,
                plugs=True) or []
        except Exception as exc:
            self.log.error(
                f"Failed to query connection on {sg}.{slot}: {exc}",
                source=_SOURCE, nodes=(sg,),
            )
            return None, False
        return (conns[0] if conns else None), True

    def _report_unhandled_displacements(self, plan, source_mat, sgs,
                                        source_config, source_pref_slot,
                                        reason):
        """Report valid source displacements the target cannot convert."""
        for sg in sgs:
            source_slot = self._resolve_node_slot(
                sg, source_pref_slot, _DEFAULT_DISPLACEMENT_SLOT)
            data, read_ok = self._collect(
                source_mat, sg, source_config,
                source_disp_slot=source_slot,
                fallback_disp_slot=_DEFAULT_DISPLACEMENT_SLOT)
            if not read_ok:
                plan.ok = False
                plan.critical.append(
                    f"{sg}: failed to read source displacement data; "
                    f"refusing to ignore an unknown displacement setup")
                continue
            if not data:
                continue
            if data.get("texture_plug"):
                plan.skipped += 1
                message = (
                    f"{sg}: valid source displacement was not converted: {reason}")
                plan.issues.append(message)
                self.log.warn(
                    message,
                    source=_SOURCE,
                    nodes=(source_mat, sg),
                    event="diagnostic",
                    details={
                        "reason_code": "displacement_not_converted",
                        "critical": False,
                        "material": source_mat,
                        "channel": "displacement",
                        "sg": sg,
                        "detail": message,
                    },
                )

    def _report_native_slot_mismatch(self, plan, source_mat, sgs,
                                     source_config, source_pref_slot,
                                     target_pref_slot):
        """Report native displacement left on the wrong slot across renderers."""
        for sg in sgs:
            source_slot = self._resolve_node_slot(
                sg, source_pref_slot, _DEFAULT_DISPLACEMENT_SLOT)
            target_slot = self._resolve_node_slot(
                sg, target_pref_slot, _DEFAULT_DISPLACEMENT_SLOT)
            if source_slot == target_slot:
                continue
            data, read_ok = self._collect(
                source_mat, sg, source_config,
                source_disp_slot=source_slot,
                fallback_disp_slot=_DEFAULT_DISPLACEMENT_SLOT)
            if not read_ok:
                plan.ok = False
                plan.critical.append(
                    f"{sg}: failed to read source displacement data; "
                    f"refusing to ignore an unknown displacement setup")
                continue
            if not data or not data.get("texture_plug"):
                continue
            wired_slot = data.get("source_slot")
            if wired_slot == target_slot:
                continue
            plan.skipped += 1
            message = (
                f"{sg}: valid native displacement remains on {wired_slot or 'the source material'}; "
                f"target displacement slot is {sg}.{target_slot}")
            plan.issues.append(message)
            self.log.warn(
                message,
                source=_SOURCE,
                nodes=(source_mat, sg),
                event="diagnostic",
                details={
                    "reason_code": "native_displacement_slot_mismatch",
                    "critical": False,
                    "material": source_mat,
                    "channel": "displacement",
                    "sg": sg,
                    "source_slot": wired_slot,
                    "target_slot": target_slot,
                    "detail": message,
                },
            )

    def _create_node(self, disp_type, disp_in, disp_scale, base_name, src_disp_data, source_mat):
        """Create one displacement node.

        Returns ``(node | None, issues, critical_reason)``.  ``node`` is None when
        the node could not be created or its texture input could not be
        connected; created nodes are never deleted (project rule), the caller
        simply refuses to commit them.
        """
        try:
            disp_node = cmds.shadingNode(disp_type, asUtility=True, name=base_name)
        except Exception as exc:
            message = f"Failed to create {disp_type}: {exc}"
            self.log.error(
                message,
                source=_SOURCE,
                nodes=(source_mat,),
                event="diagnostic",
                details={
                    "reason_code": "displacement_create_failed",
                    "critical": True,
                    "material": source_mat,
                    "channel": "displacement",
                    "node_type": disp_type,
                    "detail": message,
                },
            )
            return None, [], f"failed to create {disp_type}: {exc}"
        self.log.debug(
            f"Created displacement node {disp_node}",
            source=_SOURCE, nodes=(disp_node,),
            event="displacement",
            details={
                "category": "displacement",
                "action": "create",
                "node": disp_node,
                "node_type": disp_type,
            },
        )

        issues = []
        texture_plug = src_disp_data.get("texture_plug")
        if texture_plug and disp_in:
            if self.utils.smart_connect(texture_plug, f"{disp_node}.{disp_in}", logger=self.log):
                self.log.debug(
                    f"Connected displacement texture {texture_plug} -> {disp_node}.{disp_in}",
                    source=_SOURCE,
                    nodes=(self.utils.node_name_from_plug(texture_plug), disp_node),
                )
            else:
                reason = f"failed to connect displacement texture {texture_plug} -> {disp_node}.{disp_in}"
                self.log.error(
                    reason,
                    source=_SOURCE,
                    nodes=(self.utils.node_name_from_plug(texture_plug), disp_node),
                )
                return None, issues, reason

        scale_val = src_disp_data.get("scale")
        if disp_scale and scale_val is not None:
            try:
                cmds.setAttr(f"{disp_node}.{disp_scale}", scale_val)
                self.log.debug(f"Set {disp_node}.{disp_scale} = {scale_val!r}", source=_SOURCE, nodes=(disp_node,))
            except Exception as exc:
                # Non-critical: the node and its texture are valid, only the
                # strength falls back to the node default.
                issues.append(f"{disp_node}: displacement scale not set ({exc})")
                message = f"Failed to set displacement scale on {disp_node}: {exc}"
                self.log.warn(
                    message,
                    source=_SOURCE, nodes=(disp_node,),
                    event="diagnostic",
                    details={
                        "reason_code": "displacement_scale_not_set",
                        "critical": False,
                        "channel": "displacement",
                        "node": disp_node,
                        "detail": message,
                    },
                )
        return disp_node, issues, ""

    def _pick_output(self, disp_node, configured_attr):
        """First existing output attribute of *disp_node*, configured one first."""
        attempts = []
        if configured_attr:
            attempts.append(configured_attr)
        for fallback in _OUTPUT_FALLBACKS:
            if fallback not in attempts:
                attempts.append(fallback)

        for attr in attempts:
            try:
                if cmds.objExists(f"{disp_node}.{attr}"):
                    return attr
            except Exception as exc:
                self.log.warn(
                    f"Failed to query output {disp_node}.{attr}: {exc}",
                    source=_SOURCE, nodes=(disp_node,),
                )
        self.log.warn(f"No usable displacement output attribute found on {disp_node}",
                      source=_SOURCE, nodes=(disp_node,))
        return None

    def _collect(self, source_mat, sg, source_config,
                 source_disp_slot=_DEFAULT_DISPLACEMENT_SLOT,
                 fallback_disp_slot=_DEFAULT_DISPLACEMENT_SLOT):
        """Source displacement for one SG as ``(data | None, ok)``.

        ``ok`` False means a read failed: that is reported as a critical failure
        instead of being collapsed into "no displacement here".
        """
        src_disp_node, used_slot, read_ok = self._find_sg_displacement(
            sg, source_disp_slot, fallback_disp_slot)
        if not read_ok:
            return None, False
        if src_disp_node:
            data, parse_ok = self._parse_disp_node(src_disp_node, source_config)
            if not parse_ok or data is None:
                return None, False
            data["source_node"] = src_disp_node
            data["source_slot"] = used_slot
            return data, True

        disp_texture = source_config.displacement_texture
        disp_scale = source_config.displacement_scale
        if not disp_texture:
            self.log.debug(f"No displacement texture mapping for {source_mat}", source=_SOURCE, nodes=(source_mat,))
            return None, True

        texture_plug = None
        scale_val = 1.0
        issues = []

        # ``displacement_texture`` names an attribute of the displacement *node*
        # in most configurations; material attributes of that name exist only for
        # some renderers.  A missing plug means "no displacement here", not a
        # read failure - only an existing plug that cannot be queried is critical.
        plug = f"{source_mat}.{disp_texture}"
        try:
            plug_exists = bool(cmds.objExists(plug))
        except Exception as exc:
            self.log.warn(f"Failed to query {plug}: {exc}", source=_SOURCE, nodes=(source_mat,))
            plug_exists = False

        if not plug_exists:
            self.log.debug(f"{source_mat} has no '{disp_texture}' attribute; no direct displacement",
                           source=_SOURCE, nodes=(source_mat,))
            return None, True

        try:
            conns = cmds.listConnections(
                plug, plugs=True, source=True, destination=False) or []
            if conns:
                texture_plug = conns[0]
                self.log.debug(f"Source displacement texture plug: {texture_plug}", source=_SOURCE, nodes=(self.utils.node_name_from_plug(texture_plug), source_mat))
            else:
                self.log.debug(f"No displacement texture connected to {plug}", source=_SOURCE, nodes=(source_mat,))
        except Exception as exc:
            self.log.error(f"Failed to read displacement texture on {plug}: {exc}",
                           source=_SOURCE, nodes=(source_mat,))
            return None, False

        if disp_scale:
            scale_plug = f"{source_mat}.{disp_scale}"
            try:
                if cmds.objExists(scale_plug):
                    scale_val = cmds.getAttr(scale_plug)
                    self.log.debug(f"Source displacement scale: {scale_val!r}", source=_SOURCE, nodes=(source_mat,))
                else:
                    self.log.debug(f"{source_mat} has no '{disp_scale}' attribute; using 1.0",
                                   source=_SOURCE, nodes=(source_mat,))
            except Exception as exc:
                issues.append(f"{source_mat}: displacement scale not readable ({exc})")
                self.log.warn(f"Failed to read displacement scale {scale_plug}: {exc}", source=_SOURCE, nodes=(source_mat,))

        if not texture_plug:
            return None, True

        return {
            "texture_plug": texture_plug,
            "scale": scale_val,
            "src_node": None,
            "issues": issues,
            "source_node": None,
            "source_slot": None,
        }, True

    def _parse_disp_node(self, disp_node, source_config):
        texture_plug = None
        scale_val = 1.0
        issues = []
        for attr in getattr(source_config, "displacement_vector_inputs", ()):
            vector = f"{disp_node}.{attr}"
            try:
                if not cmds.objExists(vector):
                    continue
                driven = cmds.listConnections(vector, source=True, destination=False)
                value = None if driven else cmds.getAttr(vector)
                if not driven and isinstance(value, list) and value:
                    value = value[0]
                if driven or not isinstance(value, (list, tuple)) or any(value):
                    message = f"{vector}: vector displacement omitted; only scalar displacement is supported"
                    self.log.warn(
                        message,
                        source=_SOURCE, nodes=(disp_node,),
                        event="diagnostic",
                        details={
                            "reason_code": "vector_displacement_omitted",
                            "critical": False,
                            "channel": "displacement",
                            "node": disp_node,
                            "detail": message,
                        },
                    )
                    issues.append(message)
            except Exception as exc:
                self.log.error(f"Failed to inspect {vector}: {exc}", source=_SOURCE, nodes=(disp_node,))
                return None, False

        if source_config.displacement_texture:
            plug = f"{disp_node}.{source_config.displacement_texture}"
            try:
                plug_exists = bool(cmds.objExists(plug))
            except Exception as exc:
                self.log.warn(f"Failed to query {plug}: {exc}", source=_SOURCE, nodes=(disp_node,))
                plug_exists = False

            if plug_exists:
                try:
                    conns = cmds.listConnections(
                        plug, plugs=True, source=True, destination=False) or []
                    if conns:
                        texture_plug = conns[0]
                        self.log.debug(f"Displacement node {disp_node} texture plug: {texture_plug}", source=_SOURCE, nodes=(disp_node, self.utils.node_name_from_plug(texture_plug)))
                    else:
                        self.log.debug(f"No texture connected to {plug}", source=_SOURCE, nodes=(disp_node,))
                except Exception as exc:
                    self.log.error(f"Failed to read texture on {plug}: {exc}",
                                   source=_SOURCE, nodes=(disp_node,))
                    return None, False
            else:
                self.log.debug(
                    f"{disp_node} has no '{source_config.displacement_texture}' attribute; "
                    f"treated as no texture input", source=_SOURCE, nodes=(disp_node,))

        if source_config.displacement_scale:
            scale_plug = f"{disp_node}.{source_config.displacement_scale}"
            try:
                if cmds.objExists(scale_plug):
                    scale_val = cmds.getAttr(scale_plug)
                    self.log.debug(f"Displacement node {disp_node} scale: {scale_val!r}", source=_SOURCE, nodes=(disp_node,))
                else:
                    self.log.debug(f"{disp_node} has no '{source_config.displacement_scale}' attribute; using 1.0",
                                   source=_SOURCE, nodes=(disp_node,))
            except Exception as exc:
                issues.append(f"{disp_node}: displacement scale not readable ({exc})")
                self.log.warn(f"Failed to read scale on {scale_plug}: {exc}", source=_SOURCE, nodes=(disp_node,))

        return {
            "texture_plug": texture_plug,
            "scale": scale_val,
            "issues": issues,
        }, True

    def _find_sg_displacement(self, sg, slot=_DEFAULT_DISPLACEMENT_SLOT,
                              fallback_slot=None):
        """``(node | None, used_slot, ok)`` for the SG's displacement input.

        The renderer-specific slot is tried first; when it has no connection
        the standard slot is checked as a compatibility fallback.  Queries are
        incoming-only (``destination=False``) so a downstream connection can
        never be mistaken for the source displacement node.
        """
        candidates = [slot]
        if (isinstance(fallback_slot, str) and fallback_slot
                and fallback_slot not in candidates):
            candidates.append(fallback_slot)
        for candidate in candidates:
            try:
                conns = cmds.listConnections(
                    f"{sg}.{candidate}", source=True,
                    destination=False) or []
            except Exception as exc:
                self.log.error(
                    f"Failed to query displacement input on {sg}.{candidate}: {exc}",
                    source=_SOURCE, nodes=(sg,))
                return None, candidate, False
            if conns:
                self.log.debug(
                    f"Displacement node for {sg}.{candidate}: {conns[0]}",
                    source=_SOURCE, nodes=(sg, conns[0]))
                return conns[0], candidate, True
            self.log.debug(
                f"No displacement connected to {sg}.{candidate}",
                source=_SOURCE, nodes=(sg,))
        return None, candidates[0], True

    def _read_sg_displacement(self, sg, slot=_DEFAULT_DISPLACEMENT_SLOT,
                              fallback_slot=None):
        """``(node | None, ok)`` for the SG's displacement input."""
        node, _used_slot, ok = self._find_sg_displacement(
            sg, slot, fallback_slot)
        return node, ok
