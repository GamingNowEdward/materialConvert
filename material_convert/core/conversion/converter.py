import time

import maya.cmds as cmds

from ..config.loader import ConfigLoader
from .rules import limitation_active, resolve_limitations
from ..scene import node_utils
from ..scene.texture_stats import texture_stats_scope
from ..logger import get_logger
from ..scene.prerequisites import apply_prerequisites
from .attribute import AttributeConverter
from .cc import CCConverter
from .bump import BumpConverter
from .displacement import DisplacementConverter
from .results import ConversionResult, summarize_results

_SOURCE = "MaterialConverter"
_STANDARD_SURFACE_SLOT = "surfaceShader"
_STANDARD_DISPLACEMENT_SLOT = "displacementShader"
_STANDARD_SLOTS = (_STANDARD_SURFACE_SLOT, _STANDARD_DISPLACEMENT_SLOT)


class MaterialConverter:

    def __init__(self, logger=None, config=None):
        self.logger = logger or get_logger()
        self.config = config or ConfigLoader()
        self._in_batch = False
        self._limit_notices = set()
        self._convert_depth = 0
        self.cc_converter = CCConverter(self.config, node_utils, logger=self.logger)
        self.attr_converter = AttributeConverter(self.config, node_utils, self.cc_converter, logger=self.logger)
        self.bump_converter = BumpConverter(self.config, node_utils, logger=self.logger)
        self.disp_converter = DisplacementConverter(self.config, node_utils, logger=self.logger)

    def convert(self, source_mat, target_node_type):
        """Convert one material.  Returns a ConversionResult; never None.

        Scene wiring is reported separately from network transfer: a material
        that was created and transferred but could not be reconnected to any of
        its shading engines ends up ``unwired`` (see core.conversion.results), so the UI
        never presents it as a plain success while the scene still renders the
        old material.
        """
        if self._convert_depth:
            # A conversion triggered from inside another one (e.g. from a
            # progress callback) shares the bump/normal index, which may then be
            # stale; make the misuse visible instead of silently reusing it
            self.logger.warn(
                "Nested conversion detected while another conversion is running; "
                "the bump/normal index is shared and may be stale",
                source=_SOURCE, nodes=(source_mat,),
            )
        self._convert_depth += 1
        try:
            return self._convert_impl(source_mat, target_node_type)
        finally:
            self._convert_depth -= 1

    def _convert_impl(self, source_mat, target_node_type):
        if self._in_batch:
            self.cc_converter.begin_material()
        else:
            self.cc_converter.reset()
        if not self._in_batch:
            # A standalone conversion starts a new scene-query scope; during a
            # batch the index is shared across materials (see convert_all).
            self.bump_converter.reset_index()
        self.cc_converter.begin_transaction()
        result = ConversionResult(material=source_mat)
        try:
            self._convert_material(source_mat, target_node_type, result)
        except Exception as exc:
            self.logger.error(f"Conversion failed for {source_mat}: {exc}")
            self._rollback_cc_edges(result, source_mat)
            raise
        if result.converted:
            self.cc_converter.commit_transaction()
        else:
            self._rollback_cc_edges(result, source_mat)
        return result

    def _rollback_cc_edges(self, result, source_mat):
        had_changes = self.cc_converter.has_transaction_changes()
        try:
            failures = self.cc_converter.rollback_transaction()
        except Exception as exc:
            message = f"CC edge rollback failed for {source_mat}: {exc}"
            self.logger.error(message, nodes=(source_mat,))
            failures = [message]
        if failures:
            result.restored = False
            result.rollback_failures.extend(failures)
            self.logger.error(
                f"Failed to rollback CC edges for {source_mat}: "
                f"{'; '.join(failures)}",
                nodes=(source_mat,),
                event="cc_rollback",
                details={
                    "category": "color_correction",
                    "action": "rollback",
                    "node": source_mat,
                    "material": source_mat,
                    "restored": False,
                    "failures": list(failures),
                    "impact_uncertain": True,
                },
            )
            if result.reason:
                result.reason = f"{result.reason}; CC edge rollback failed"
            else:
                result.reason = "CC edge rollback failed"
        elif had_changes and not result.sg_failures:
            result.restored = True
        return failures

    def _convert_material(self, source_mat, target_node_type, result):
        with self.logger.scope(source=_SOURCE, material=source_mat, target=target_node_type):
            try:
                source_node_type = node_utils.identify_node_type(source_mat, logger=self.logger)
            except Exception as exc:
                self.logger.error(f"Failed to identify source material type for {source_mat}: {exc}", nodes=(source_mat,))
                result.reason = f"failed to identify source material type: {exc}"
                return result

            source_config = self.config.get_material_config(source_node_type)
            target_config = self.config.get_material_config(target_node_type)

            if not source_config:
                self.logger.error(f"Unknown source material type: {source_node_type}")
                result.reason = f"unknown source material type: {source_node_type}"
                return result
            if not target_config:
                self.logger.error(f"Unknown target material type: {target_node_type}")
                result.reason = f"unknown target material type: {target_node_type}"
                return result

            source_renderer = self.config.get_renderer_name(source_node_type)
            target_renderer = self.config.get_renderer_name(target_node_type)

            self.logger.info(
                f"Converting: {source_mat} ({self.config.get_display_name(source_node_type)}) "
                f"-> {self.config.get_display_name(target_node_type)}",
                nodes=(source_mat,),
                event="material_start",
                details={
                    "material": source_mat,
                    "source_type": source_node_type,
                    "source_display": self.config.get_display_name(source_node_type),
                    "target_type": target_node_type,
                    "target_display": self.config.get_display_name(target_node_type),
                    "source_renderer": source_renderer,
                    "target_renderer": target_renderer,
                },
            )
            self.logger.debug(f"Renderer path: {source_renderer} -> {target_renderer}")

            try:
                attr_info = self.attr_converter.collect_attrs(source_mat, source_config)
            except Exception as exc:
                self.logger.error(f"Failed to collect attributes from {source_mat}: {exc}", nodes=(source_mat,))
                result.reason = f"failed to collect attributes: {exc}"
                return result

            for notice in resolve_limitations(source_config, target_config):
                if limitation_active(notice, source_config, attr_info):
                    self.logger.warn(notice.text, nodes=(source_mat,),
                                     code="channel_limit")
                    result.issues.append(notice.text)
                elif not self._in_batch or notice.text not in self._limit_notices:
                    self.logger.info(notice.text, code="channel_limit")
                    if self._in_batch:
                        self._limit_notices.add(notice.text)

            # Enumerate every shading engine once, BEFORE creating anything: a
            # failure here means the result cannot be wired, so abort instead of
            # silently reporting success (displacement also needs the SG list).
            sgs, sgs_ok = self._find_shading_engines(source_mat, source_config.material_output)
            if not sgs_ok:
                self.logger.error(
                    f"Failed to enumerate shading engines for {source_mat}; conversion aborted",
                    nodes=(source_mat,),
                    event="diagnostic",
                    details={
                        "reason_code": "shading_engine_query_failed",
                        "critical": True,
                        "material": source_mat,
                        "channel": "shading_engine",
                    },
                )
                result.reason = "failed to enumerate shading engines"
                return result
            result.total_sgs = len(sgs)

            suffix = target_config.short_name or "converted"
            base_name = source_mat + "_" + suffix
            try:
                new_mat = node_utils.create_target_material(target_node_type, base_name, logger=self.logger)
            except Exception as exc:
                self.logger.error(
                    f"Failed to create target material {target_node_type} ({base_name}): {exc}",
                    nodes=(source_mat,),
                    event="diagnostic",
                    details={
                        "reason_code": "material_create_failed",
                        "critical": True,
                        "material": source_mat,
                        "channel": "material",
                        "target_type": target_node_type,
                    },
                )
                result.reason = f"failed to create target material: {exc}"
                return result
            result.new_material = new_mat
            result.created = True
            self.logger.info(
                f"Created: {new_mat}",
                nodes=(new_mat,),
                event="material_creation",
                details={
                    "category": "material",
                    "action": "create",
                    "node": new_mat,
                    "material": source_mat,
                    "source_type": source_node_type,
                    "target_type": target_node_type,
                    "target_renderer": target_renderer,
                },
            )

            if not apply_prerequisites(new_mat, target_config, logger=self.logger):
                self.logger.error(
                    f"Failed to apply prerequisites to {new_mat}; conversion aborted",
                    nodes=(new_mat,),
                    event="diagnostic",
                    details={
                        "reason_code": "prerequisite_failed",
                        "critical": True,
                        "material": source_mat,
                        "node": new_mat,
                        "channel": "material",
                    },
                )
                result.reason = "failed to apply prerequisites"
                return result

            disp_plan = None
            try:
                if source_renderer == target_renderer:
                    self.logger.debug("Same renderer: reusing existing bump/normal node", source=_SOURCE)
                    cc_cache = {}
                    bump_outcome = self.bump_converter.reuse_existing(source_mat, new_mat, source_renderer)
                else:
                    cc_cache = self.cc_converter.collect_chains(
                        attr_info, target_renderer=target_renderer)
                    bump_outcome = self.bump_converter.convert(source_mat, new_mat, source_renderer, target_renderer)

                # Limitations (e.g. an object-space normal on a target without a
                # space switch) are reported, not silently dropped.
                result.issues.extend(bump_outcome.issues)
                if not bump_outcome:
                    self.logger.error(
                        f"Bump/Normal conversion failed for {source_mat}: "
                        f"{'; '.join(bump_outcome.critical) or 'unknown cause'}",
                        nodes=(source_mat, new_mat),
                        event="diagnostic",
                        details={
                            "reason_code": "bump_normal_conversion_failed",
                            "critical": True,
                            "material": source_mat,
                            "node": new_mat,
                            "channel": "normal_bump",
                            "critical_details": list(bump_outcome.critical),
                        },
                    )
                    result.reason = "bump/normal conversion failed"
                    return result

                report = self.attr_converter.transfer_all(
                    new_mat, source_config, target_config, target_renderer,
                    attr_info, cc_cache,
                    invert_attrs=self._resolve_inverted_attrs(source_mat, source_config),
                    source_mat=source_mat,
                )
                if report.critical:
                    self.logger.error(
                        f"Critical attribute transfer failure for {source_mat}: "
                        f"{'; '.join(report.critical)}",
                        nodes=(new_mat,),
                        event="diagnostic",
                        details={
                            "reason_code": "attribute_transfer_critical",
                            "critical": True,
                            "material": source_mat,
                            "node": new_mat,
                            "channel": "attributes",
                            "critical_details": list(report.critical),
                        },
                    )
                    result.reason = "critical attribute transfer failure"
                    return result
                result.issues.extend(report.issues)

                if source_renderer != target_renderer:
                    # Prepare only: displacement nodes are created and validated
                    # here, but no shading engine is touched until the commit
                    # phase below, so a later failure cannot leave a mixed scene.
                    disp_plan = self.disp_converter.prepare(
                        source_mat, new_mat, source_config, target_config,
                        target_renderer, sgs, source_renderer=source_renderer)
                    result.issues.extend(disp_plan.issues)
                    if not disp_plan.ok:
                        self.logger.error(
                            f"Displacement preparation failed for {source_mat}: "
                            f"{'; '.join(disp_plan.critical) or 'unknown cause'}",
                            nodes=(source_mat, new_mat),
                            event="diagnostic",
                            details={
                                "reason_code": "displacement_conversion_failed",
                                "critical": True,
                                "material": source_mat,
                                "node": new_mat,
                                "channel": "displacement",
                                "critical_details": list(disp_plan.critical),
                            },
                        )
                        result.reason = "displacement conversion failed"
                        return result
            except Exception as exc:
                self.logger.error(
                    f"Conversion failed for {source_mat}: {exc}",
                    nodes=(source_mat,),
                    event="diagnostic",
                    details={
                        "reason_code": "conversion_exception",
                        "critical": True,
                        "material": source_mat,
                        "node": new_mat,
                        "channel": "conversion",
                    },
                )
                result.reason = f"conversion failed: {exc}"
                return result

            committed = self._commit_shading_engines(
                result, source_mat, new_mat, sgs, disp_plan,
                output_attr=target_config.material_output,
                source_renderer=source_renderer,
                target_renderer=target_renderer)
            if committed.converted:
                # The Alpha Is Luminance fix mutates shared source texture
                # nodes, so it must run only after the conversion and SG commit
                # succeeded (including floating materials with no SGs).  A
                # cross-renderer export of a metallic-model material must leave
                # those shared source textures untouched.
                if self._metallic_model_alpha_guard(
                        source_config, source_renderer, target_renderer):
                    self.logger.debug(
                        f"Skipping Alpha Is Luminance fix for {new_mat}: cross-renderer "
                        f"conversion of a metallic-model source must not modify shared textures",
                        nodes=(source_mat, new_mat),
                    )
                else:
                    try:
                        alpha_issues = self.attr_converter.apply_alpha_luminance(
                            new_mat, target_renderer, target_config)
                    except Exception as exc:
                        self.logger.warn(
                            f"Failed to apply Alpha Is Luminance fix for {new_mat}: {exc}",
                            nodes=(new_mat,),
                        )
                        alpha_issues = [f"alphaIsLuminance fix failed: {exc}"]
                    if alpha_issues:
                        committed.issues.extend(alpha_issues)
            return committed

    @staticmethod
    def _metallic_model_alpha_guard(source_config, source_renderer, target_renderer):
        """True when shared source textures must not be touched by alpha fixes.

        A material with a declared metallic model derives its metallic channels
        from source texture statistics; a cross-renderer conversion consumes
        those textures, so mutating the shared source ``file`` nodes afterwards
        would alter the user's source shader.  ``isinstance(..., dict)`` also
        keeps MagicMock-backed configs from looking like a non-empty model.
        """
        if source_renderer == target_renderer:
            return False
        model = getattr(source_config, "metallic_model", None)
        return isinstance(model, dict) and bool(model)

    def _resolve_renderer_slots(self, renderer):
        """Return ``(surface_slot, displacement_slot)`` from the config.

        Falls back to Maya's standard slots when the config object has no
        ``get_renderer_slots`` (mocks and older loaders) or returns an invalid
        value, so tests and renderers without dedicated slots stay compatible.
        """
        getter = getattr(self.config, "get_renderer_slots", None)
        if not callable(getter):
            return _STANDARD_SLOTS
        try:
            slots = getter(renderer)
        except Exception as exc:
            self.logger.warn(
                f"Failed to resolve shading engine slots for renderer {renderer!r}: {exc}; "
                f"using standard slots",
                source=_SOURCE,
            )
            return _STANDARD_SLOTS
        if (isinstance(slots, (tuple, list)) and len(slots) == 2
                and all(isinstance(slot, str) and slot for slot in slots)):
            return (slots[0], slots[1])
        self.logger.debug(
            f"Renderer {renderer!r} returned invalid shading engine slots {slots!r}; "
            f"using standard slots",
            source=_SOURCE,
        )
        return _STANDARD_SLOTS

    def _slot_exists(self, node, slot):
        """Whether *slot* exists on *node*; standard SG slots are assumed present."""
        if slot in _STANDARD_SLOTS:
            return True
        obj_exists = getattr(cmds, "objExists", None)
        if not callable(obj_exists):
            self.logger.debug(
                f"Cannot query existence of {node}.{slot}; falling back to standard slot",
                source=_SOURCE, nodes=(node,),
            )
            return False
        plug = f"{node}.{slot}"
        try:
            return bool(obj_exists(plug))
        except Exception as exc:
            self.logger.warn(
                f"Failed to query {plug}: {exc}; falling back to standard slot",
                source=_SOURCE, nodes=(node,),
            )
            return False

    def _resolve_node_slot(self, node, preferred, standard):
        """Prefer a renderer-specific slot, falling back when it is absent."""
        if not isinstance(preferred, str) or not preferred:
            return standard
        if preferred == standard or self._slot_exists(node, preferred):
            return preferred
        self.logger.debug(
            f"{node} has no {preferred} slot; falling back to {standard}",
            source=_SOURCE, nodes=(node,),
        )
        return standard

    def _build_slot_map(self, sgs, source_renderer=None, target_renderer=None,
                        disp_plan=None):
        """Resolve the source/target surface and displacement slots per SG."""
        src_pref_surface, src_pref_disp = self._resolve_renderer_slots(source_renderer)
        tgt_pref_surface, tgt_pref_disp = self._resolve_renderer_slots(target_renderer)
        plan_slots = getattr(disp_plan, "slots", None)
        if not isinstance(plan_slots, dict):
            plan_slots = {}
        slot_map = {}
        for sg in sgs:
            planned_disp = plan_slots.get(sg)
            target_disp = (
                planned_disp
                if isinstance(planned_disp, str) and planned_disp
                else self._resolve_node_slot(
                    sg, tgt_pref_disp, _STANDARD_DISPLACEMENT_SLOT)
            )
            slot_map[sg] = {
                "source_surface": self._resolve_node_slot(
                    sg, src_pref_surface, _STANDARD_SURFACE_SLOT),
                "target_surface": self._resolve_node_slot(
                    sg, tgt_pref_surface, _STANDARD_SURFACE_SLOT),
                "source_displacement": self._resolve_node_slot(
                    sg, src_pref_disp, _STANDARD_DISPLACEMENT_SLOT),
                "target_displacement": target_disp,
            }
        return slot_map

    def _commit_shading_engines(self, result, source_mat, new_mat, sgs, disp_plan=None,
                                output_attr="outColor", source_renderer=None,
                                target_renderer=None):
        """Wire the new material into every SG as one transaction.

        The previous slot wiring is snapshotted first.  If the snapshot is
        incomplete or a target slot is occupied by an unrelated node the commit
        is aborted **before** anything is rewired, because a failure could then
        not be rolled back and the scene could be left half-wired.  If a
        connection fails after that, every touched SG slot is restored and the
        material is reported as failed: a half-converted scene where one SG
        renders the new material and another still renders the old one must
        never be presented as success.
        """
        slot_map = self._build_slot_map(
            sgs, source_renderer=source_renderer,
            target_renderer=target_renderer, disp_plan=disp_plan)
        snapshot, unreadable = self._snapshot_sg_wiring(sgs, slot_map=slot_map)
        if unreadable:
            # Nothing has been rewired yet; abort so the transaction can never
            # leave a partially rewired scene behind.
            result.sg_failures = [
                {"sg": sg, "reason": f"could not read {sg}.{attr} for the wiring snapshot: {exc}"}
                for sg, attr, exc in unreadable
            ]
            result.wired = 0
            result.reason = "failed to snapshot shading engine wiring"
            self.logger.error(
                f"Aborting conversion of {source_mat}: the shading engine wiring could not be "
                f"snapshotted, so a failed commit could not be rolled back; nothing was rewired: "
                f"{'; '.join(item['reason'] for item in result.sg_failures)}",
                nodes=(source_mat, new_mat, *[sg for sg, _attr, _exc in unreadable]),
                event="sg_commit",
                details={
                    "category": "sg",
                    "action": "abort",
                    "reason_code": "snapshot_failed",
                    "material": source_mat,
                    "new_material": new_mat,
                    "node": new_mat,
                    "total_sgs": len(sgs),
                    "failures": list(result.sg_failures),
                },
            )
            return result

        conflicts = self._find_wiring_conflicts(
            snapshot, sgs, source_mat, new_mat, slot_map, disp_plan)
        if conflicts:
            result.sg_failures = conflicts
            result.wired = 0
            result.reason = "refusing to overwrite unrelated shading engine connection"
            self.logger.error(
                f"Aborting conversion of {source_mat}: existing shading engine connections "
                f"belonging to other networks would be overwritten; nothing was rewired: "
                f"{'; '.join(item['reason'] for item in conflicts)}",
                nodes=(source_mat, new_mat, *[item["sg"] for item in conflicts]),
                event="sg_commit",
                details={
                    "category": "sg",
                    "action": "abort",
                    "reason_code": "wiring_conflict",
                    "material": source_mat,
                    "new_material": new_mat,
                    "node": new_mat,
                    "total_sgs": len(sgs),
                    "failures": list(conflicts),
                },
            )
            return result

        failures = []
        wired_nodes = []
        touched_slots = set()

        for sg in sgs:
            info = slot_map[sg]
            target_surface = info["target_surface"]
            target_plug = f"{sg}.{target_surface}"
            try:
                cmds.connectAttr(f"{new_mat}.{output_attr}", target_plug, force=True)
                wired_nodes.append(sg)
                touched_slots.add((sg, target_surface))
                connection_details = {
                    "category": "sg",
                    "action": "commit",
                    "node": sg,
                    "sg": sg,
                    "slot": target_surface,
                    "plug": target_plug,
                    "material": source_mat,
                    "source_material": source_mat,
                    "target_material": new_mat,
                }
                replaced_connection = snapshot.get(sg, {}).get(target_surface)
                if replaced_connection and \
                        node_utils.node_name_from_plug(replaced_connection) != new_mat:
                    connection_details["replaced_connection"] = replaced_connection
                    connection_details["old_node"] = node_utils.node_name_from_plug(
                        replaced_connection)
                    connection_details["secondary_action"] = "replace"
                self.logger.info(
                    f"Reconnected shading engine: {new_mat}.{output_attr} -> {target_plug}",
                    nodes=(new_mat, sg),
                    event="sg_connection",
                    details=connection_details)
            except Exception as exc:
                reason = f"failed to connect {new_mat}.{output_attr} -> {target_plug}: {exc}"
                self.logger.error(reason, nodes=(new_mat, sg))
                failures.append({"sg": sg, "reason": reason})
                continue

            # With a renderer-specific target slot the old source connection
            # lives on a different slot.  Disconnect only connections owned by
            # the converted source material; other renderers' slots are kept.
            # Displacement edges belong exclusively to the displacement plan.
            for slot in dict.fromkeys((info["source_surface"], _STANDARD_SURFACE_SLOT)):
                original = snapshot[sg].get(slot)
                if slot == target_surface or not original:
                    continue
                if node_utils.node_name_from_plug(original) != source_mat:
                    continue
                try:
                    cmds.disconnectAttr(original, f"{sg}.{slot}")
                    touched_slots.add((sg, slot))
                    self.logger.info(
                        f"Disconnected old material connection: {original} -> {sg}.{slot}",
                        nodes=(new_mat, source_mat, sg),
                        event="sg_connection",
                        details={
                            "category": "sg",
                            "action": "replace",
                            "node": sg,
                            "sg": sg,
                            "slot": slot,
                            "old_connection": original,
                            "material": source_mat,
                            "source_material": source_mat,
                            "target_material": new_mat,
                        })
                except Exception as exc:
                    reason = (
                        f"failed to disconnect old material {original} -> {sg}.{slot}: {exc}")
                    self.logger.error(reason, nodes=(source_mat, sg))
                    failures.append({"sg": sg, "reason": reason})
                    break

        if disp_plan is not None and not failures:
            disp_failures = self.disp_converter.apply(disp_plan)
            failures.extend(disp_failures)
            applied_slots = getattr(disp_plan, "applied_slots", None)
            if isinstance(applied_slots, (list, tuple, set)):
                for item in applied_slots:
                    if (isinstance(item, (tuple, list)) and len(item) == 2
                            and all(isinstance(part, str) for part in item)):
                        touched_slots.add((item[0], item[1]))
            else:
                self._add_planned_disp_touched_slots(
                    disp_plan, disp_failures, slot_map, touched_slots)

        if failures:
            restored = self._restore_sg_wiring(snapshot, touched_slots=touched_slots)
            result.restored = restored
            result.sg_failures = failures
            result.wired_before_rollback = len(wired_nodes)
            result.wired = 0
            result.reason = "shading engine commit failed"
            self.logger.error(
                f"Shading engine commit failed for {new_mat}; "
                f"{len(wired_nodes)} of {result.total_sgs} SG(s) had been wired and "
                f"{'were' if restored else 'were NOT fully'} restored: "
                f"{'; '.join(item['reason'] for item in failures)}",
                nodes=(source_mat, new_mat, *[item["sg"] for item in failures]),
                event="sg_commit",
                details={
                    "category": "sg",
                    "action": "rollback",
                    "reason_code": "sg_commit_failed",
                    "material": source_mat,
                    "source_material": source_mat,
                    "new_material": new_mat,
                    "node": new_mat,
                    "restored": bool(restored),
                    "wired_before_rollback": len(wired_nodes),
                    "total_sgs": result.total_sgs,
                    "failures": list(failures),
                    "sgs": list(sgs),
                },
            )
            return result

        result.converted = True
        result.wired = len(wired_nodes)
        if wired_nodes:
            self.logger.info(
                f"Reconnected {result.wired} shading engine(s); old material disconnected: {source_mat}",
                nodes=(source_mat, new_mat, *wired_nodes),
                event="sg_commit",
                details={
                    "category": "sg",
                    "action": "commit",
                    "material": source_mat,
                    "source_material": source_mat,
                    "new_material": new_mat,
                    "node": new_mat,
                    "wired": result.wired,
                    "total_sgs": result.total_sgs,
                    "sgs": list(wired_nodes),
                },
            )
        elif result.total_sgs:
            self.logger.error(
                f"No shading engine reconnected for {new_mat}: {result.total_sgs} shading engine(s) "
                f"of {source_mat} still reference the old material",
                nodes=(source_mat, new_mat),
                event="sg_commit",
                details={
                    "category": "sg",
                    "action": "abort",
                    "reason_code": "no_sg_reconnected",
                    "material": source_mat,
                    "new_material": new_mat,
                    "node": new_mat,
                    "total_sgs": result.total_sgs,
                },
            )
            result.reason = "shading engine reconnection failed"
        else:
            self.logger.warn(
                f"No shading engine connected for {new_mat}",
                nodes=(new_mat,),
                event="sg_commit",
                details={
                    "category": "sg",
                    "action": "commit",
                    "material": source_mat,
                    "new_material": new_mat,
                    "node": new_mat,
                    "wired": 0,
                    "total_sgs": 0,
                    "floating": True,
                },
            )

        return result

    def _find_wiring_conflicts(self, snapshot, sgs, source_mat, new_mat,
                               slot_map, disp_plan):
        """Target slots whose existing connection belongs to an unrelated node."""
        conflicts = []
        disp_sgs = set()
        planned_disp_nodes = {}
        entries = getattr(disp_plan, "entries", None)
        if isinstance(entries, (list, tuple)):
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                sg = entry.get("sg")
                if isinstance(sg, str):
                    disp_sgs.add(sg)
                    if isinstance(entry.get("node"), str):
                        planned_disp_nodes[sg] = entry["node"]
        plan_source_nodes = getattr(disp_plan, "source_nodes", None)
        if not isinstance(plan_source_nodes, dict):
            plan_source_nodes = {}

        for sg in sgs:
            entry = snapshot.get(sg, {})
            target_surface = slot_map[sg]["target_surface"]
            existing = entry.get(target_surface)
            if existing:
                node = node_utils.node_name_from_plug(existing)
                if node not in (source_mat, new_mat):
                    conflicts.append({
                        "sg": sg,
                        "reason": (
                            f"refusing to overwrite {sg}.{target_surface}: "
                            f"connected to unrelated node {node}"),
                    })
            if sg in disp_sgs:
                target_disp = slot_map[sg]["target_displacement"]
                existing = entry.get(target_disp)
                if existing:
                    node = node_utils.node_name_from_plug(existing)
                    source_node = plan_source_nodes.get(sg)
                    if not isinstance(source_node, str) or not source_node:
                        source_slot = slot_map[sg]["source_displacement"]
                        plug = entry.get(source_slot)
                        if not plug and source_slot != _STANDARD_DISPLACEMENT_SLOT:
                            plug = entry.get(_STANDARD_DISPLACEMENT_SLOT)
                        if plug:
                            source_node = node_utils.node_name_from_plug(plug)
                    allowed = {
                        name for name in (source_node, planned_disp_nodes.get(sg))
                        if isinstance(name, str) and name
                    }
                    if node not in allowed:
                        conflicts.append({
                            "sg": sg,
                            "reason": (
                                f"refusing to overwrite {sg}.{target_disp}: "
                                f"connected to unrelated node {node}"),
                        })
        return conflicts

    def _add_planned_disp_touched_slots(self, disp_plan, disp_failures,
                                        slot_map, touched_slots):
        """Fallback touched-slot bookkeeping for plans without ``applied_slots``."""
        entries = getattr(disp_plan, "entries", None)
        if not isinstance(entries, (list, tuple)):
            return
        failed_sgs = {
            item.get("sg") for item in disp_failures if isinstance(item, dict)
        }
        plan_slots = getattr(disp_plan, "slots", None)
        if not isinstance(plan_slots, dict):
            plan_slots = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            sg = entry.get("sg")
            if not isinstance(sg, str) or sg in failed_sgs:
                continue
            slot = plan_slots.get(sg)
            if not isinstance(slot, str) or not slot:
                slot = slot_map.get(sg, {}).get(
                    "target_displacement", _STANDARD_DISPLACEMENT_SLOT)
            touched_slots.add((sg, slot))

    def _snapshot_sg_wiring(self, sgs, slot_map=None):
        """Record the current upstream connection of every relevant SG slot.

        Returns ``(snapshot, unreadable)``.  ``unreadable`` lists
        ``(sg, attr, exc)`` for every slot whose read failed: such a snapshot
        must not be used, because a later commit failure could not be rolled
        back, so the caller aborts before touching the scene.
        """
        if slot_map is None:
            slot_map = self._build_slot_map(sgs)
        snapshot = {}
        unreadable = []
        for sg in sgs:
            info = slot_map.get(sg, {})
            candidates = [
                info.get("source_surface"),
                info.get("target_surface"),
                info.get("source_displacement"),
                info.get("target_displacement"),
                _STANDARD_SURFACE_SLOT,
                _STANDARD_DISPLACEMENT_SLOT,
            ]
            slots = list(dict.fromkeys(
                slot for slot in candidates if isinstance(slot, str) and slot))
            entry = {}
            for attr in slots:
                try:
                    conns = cmds.listConnections(
                        f"{sg}.{attr}", source=True, destination=False, plugs=True) or []
                    entry[attr] = conns[0] if conns else None
                except Exception as exc:
                    self.logger.warn(
                        f"Failed to snapshot {sg}.{attr}: {exc}",
                        nodes=(sg,),
                    )
                    entry[attr] = None
                    unreadable.append((sg, attr, exc))
            snapshot[sg] = entry
        return snapshot, unreadable

    def _restore_sg_wiring(self, snapshot, touched=None, touched_slots=None):
        """Restore snapshotted SG wiring; returns True when everything was restored.

        ``touched_slots`` is a set of ``(sg, slot)`` pairs actually rewritten
        by this commit; only those slots are restored.  When it is omitted,
        ``touched`` may list SG names and every snapshotted slot of those SGs is
        restored (the historical behaviour).
        """
        legacy_keys = {
            "surface": _STANDARD_SURFACE_SLOT,
            "displacement": _STANDARD_DISPLACEMENT_SLOT,
        }
        selected_slots = set(touched_slots) if touched_slots is not None else None
        touched_sgs = (
            None if selected_slots is not None
            else (set(snapshot) if touched is None else set(touched))
        )
        restored_all = True
        restored_nodes = []
        for sg, entry in snapshot.items():
            for key, original in entry.items():
                attr = legacy_keys.get(key, key)
                if selected_slots is not None:
                    if (sg, attr) not in selected_slots:
                        continue
                elif sg not in touched_sgs:
                    continue
                try:
                    if original is None:
                        # Only drop a connection we actually created; when the
                        # commit never reached this slot there is nothing to undo.
                        conns = cmds.listConnections(
                            f"{sg}.{attr}", source=True, destination=False, plugs=True) or []
                        if not conns:
                            continue
                        # disconnectAttr needs (source, destination): the upstream
                        # plugs are the sources.
                        for plug in conns:
                            cmds.disconnectAttr(plug, f"{sg}.{attr}")
                    else:
                        cmds.connectAttr(original, f"{sg}.{attr}", force=True)
                    restored_nodes.append(sg)
                except Exception as exc:
                    restored_all = False
                    self.logger.error(
                        f"Failed to restore {sg}.{attr}: {exc}",
                        nodes=(sg,),
                        event="sg_restore_failure",
                        details={
                            "category": "sg",
                            "action": "rollback",
                            "node": sg,
                            "sg": sg,
                            "slot": attr,
                            "restored": False,
                            "impact_uncertain": True,
                            "failure": str(exc),
                        },
                    )
        if restored_nodes:
            unique_restored = list(dict.fromkeys(restored_nodes))
            self.logger.info(
                f"Restored {len(set(restored_nodes))} shading engine(s) to their pre-conversion wiring",
                nodes=tuple(unique_restored),
                event="sg_restore",
                details={
                    "category": "sg",
                    "action": "rollback",
                    "restored": bool(restored_all),
                    "restored_sgs": unique_restored,
                    "nodes": unique_restored,
                },
            )
        return restored_all

    def _find_shading_engines(self, source_mat, output_attr="outColor"):
        """Shading engines fed by *source_mat* as ``(list, ok)``.

        ``output_attr`` is the material's output attribute (config-driven, Maya
        default ``outColor``).  ``ok`` is False when the query itself
        fails, so the caller can abort rather than treat a failed enumeration as
        "no shading engine" (which would silently report a floating material as
        a success).
        """
        try:
            connected = cmds.listConnections(
                f"{source_mat}.{output_attr}", type="shadingEngine") or []
            # One SG can be fed through several renderer slots; keep the first
            # occurrence so a material is never committed twice.
            return (list(dict.fromkeys(connected)), True)
        except Exception as exc:
            self.logger.warn(f"Failed to query shading engines for {source_mat}: {exc}", nodes=(source_mat,))
            return ([], False)

    def _resolve_inverted_attrs(self, source_mat, source_config):
        """Common attributes whose source value must be inverted (1 - x) on transfer.

        Declared in the source config under ``material.invert`` as
        ``{common_attr: {attribute, value}}``: the channel inverts when the source
        material's ``attribute`` equals ``value`` (a bare ``true`` inverts always).
        Only generic attribute names are used here; renderer specifics stay in JSON.
        """
        inverted = set()
        for common_attr, spec in source_config.get_inverts().items():
            if not source_config.get_maya_attr(common_attr):
                self.logger.debug(
                    f"invert declared for unmapped common attr {common_attr}; ignored",
                    source=_SOURCE, nodes=(source_mat,),
                )
                continue

            if spec is True:
                inverted.add(common_attr)
                continue

            if not isinstance(spec, dict):
                self.logger.warn(
                    f"Invalid invert spec for {common_attr}: {spec!r}",
                    source=_SOURCE, nodes=(source_mat,),
                )
                continue

            toggle_attr = spec.get("attribute")
            toggle_value = spec.get("value")
            if not toggle_attr or toggle_value is None:
                self.logger.warn(
                    f"Incomplete invert spec for {common_attr}: {spec!r}",
                    source=_SOURCE, nodes=(source_mat,),
                )
                continue

            try:
                actual = cmds.getAttr(f"{source_mat}.{toggle_attr}")
            except Exception as exc:
                self.logger.warn(
                    f"Failed to read {source_mat}.{toggle_attr} for invert decision "
                    f"on {common_attr}: {exc}; assuming inverted (glossiness default)",
                    source=_SOURCE, nodes=(source_mat,),
                )
                inverted.add(common_attr)
                continue

            if actual == toggle_value:
                inverted.add(common_attr)
                self.logger.debug(
                    f"{common_attr}: invert enabled ({source_mat}.{toggle_attr}={actual!r})",
                    source=_SOURCE, nodes=(source_mat,),
                )

        if inverted:
            self.logger.debug(
                f"Inverted common attr(s): {sorted(inverted)}",
                source=_SOURCE, nodes=(source_mat,),
            )
        return inverted

    def _convert_one_safe(self, mat, target_node_type):
        """Batch item wrapper: never raises, always returns a ConversionResult."""
        try:
            source_type = node_utils.identify_node_type(mat, logger=self.logger)
        except Exception as exc:
            message = f"Skipped {mat}: failed to identify node type: {exc}"
            self.logger.warn(
                message,
                nodes=(mat,),
                event="material_skipped",
                details={"material": mat, "reason_code": "identify_failed",
                         "reason": message, "target_type": target_node_type},
            )
            return ConversionResult(material=mat, skipped=True, reason=message)

        if source_type == target_node_type:
            message = f"Skipped {mat}: already {self.config.get_display_name(target_node_type)}"
            self.logger.skip(
                message,
                nodes=(mat,),
                event="material_skipped",
                details={"material": mat, "source_type": source_type,
                         "target_type": target_node_type,
                         "reason_code": "already_target", "reason": message},
            )
            return ConversionResult(material=mat, skipped=True, reason=message)

        try:
            return self.convert(mat, target_node_type)
        except Exception as exc:
            self.logger.error(
                f"Conversion raised for {mat}: {exc}",
                nodes=(mat,),
                event="diagnostic",
                details={
                    "reason_code": "conversion_exception",
                    "critical": True,
                    "material": mat,
                    "channel": "conversion",
                },
            )
            return ConversionResult(material=mat, reason=f"conversion raised: {exc}")

    @texture_stats_scope
    def convert_all(self, materials, target_node_type, on_progress=None):
        """Batch conversion with an optional per-material progress callback.

        ``on_progress(done, total, result)`` is invoked after each material on
        the calling thread.  Exceptions raised by the callback are logged and
        ignored so that feedback can never abort or change the batch.  Returns
        the list of ConversionResult in input order.
        """
        return self._run_batch(
            materials, target_node_type, on_progress=on_progress)

    def _run_batch(self, materials, target_node_type, on_progress=None):
        total = len(materials)
        self.logger.info(
            f"=== Batch conversion started: {total} material(s) -> {target_node_type} ===",
            source=_SOURCE,
        )
        results = []
        started = time.perf_counter()

        self._in_batch = True
        self._limit_notices.clear()
        self.bump_converter.reset_index()
        self.cc_converter.begin_batch()
        self.attr_converter.begin_emission_batch()
        try:
            cmds.undoInfo(openChunk=True)
        except Exception as exc:
            self.logger.warn(f"Failed to open undo chunk: {exc}", source=_SOURCE)

        try:
            for index, mat in enumerate(materials, start=1):
                with self.logger.scope(source=_SOURCE, material=mat, target=target_node_type):
                    result = self._convert_one_safe(mat, target_node_type)
                results.append(result)
                if on_progress is not None:
                    try:
                        on_progress(index, total, result)
                    except Exception as exc:
                        self.logger.warn(f"Progress callback failed after {index}/{total}: {exc}", source=_SOURCE)
        finally:
            self._in_batch = False
            self.cc_converter.end_batch()
            self.attr_converter.end_emission_batch()
            self.bump_converter.reset_index()
            try:
                cmds.undoInfo(closeChunk=True)
            except Exception as exc:
                self.logger.warn(f"Failed to close undo chunk: {exc}", source=_SOURCE)

        elapsed = time.perf_counter() - started
        summary = summarize_results(results)
        avg_ms = (elapsed * 1000.0 / total) if total else 0.0

        self.logger.info(
            f"=== Batch conversion finished: {summary['converted']} converted, "
            f"{summary['skipped']} skipped, {summary['failed']} failed "
            f"in {elapsed:.3f}s ({avg_ms:.2f} ms/material) ===",
            source=_SOURCE,
            event="batch_summary",
            details={
                "category": "conversion_batch",
                "target_type": target_node_type,
                "total": total,
                "summary": dict(summary),
                "elapsed_seconds": elapsed,
            },
        )
        if summary["unwired"]:
            self.logger.warn(
                f"{summary['unwired']} material(s) were created but could not be wired to any "
                f"shading engine; the scene still uses the old materials",
                source=_SOURCE,
            )
        if summary["partial_wired"]:
            self.logger.warn(
                f"{summary['partial_wired']} material(s) were wired to only some shading engines",
                source=_SOURCE,
            )
        if summary["with_issues"]:
            self.logger.warn(
                f"{summary['with_issues']} material(s) converted with channel issue(s); "
                f"see the WARN entries above",
                source=_SOURCE,
            )
        if summary["failed"]:
            self.logger.warn(f"{summary['failed']} material(s) failed during batch conversion", source=_SOURCE)
        rolled_back = [r for r in results if r.wired_before_rollback]
        if rolled_back:
            # Partial wiring is rolled back by design, but the count of SGs that
            # *had* been wired is the diagnostic a plain "failed" hides.
            self.logger.warn(
                f"{len(rolled_back)} material(s) had shading engine(s) wired and then "
                f"rolled back after a later SG failed: "
                f"{', '.join(f'{r.material} ({r.wired_before_rollback}/{r.total_sgs})' for r in rolled_back)}",
                source=_SOURCE,
            )

        return results
