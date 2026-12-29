import maya.cmds as cmds

from .bump_reader import BumpReader
from ..logger import get_logger
from ..scene.node_utils import P2D_CONNECTIONS, find_connected_bn_node
from .results import TransferOutcome

_SOURCE = "BumpConverter"

#: String attribute stamped on file nodes materialized by this converter.
#: It records which legacy node the file belongs to, so reuse never depends on
#: guessing ownership from the node name alone.
_EMBEDDED_MARKER = "mcEmbeddedSource"


class BumpConverter:

    def __init__(self, config, utils, logger=None):
        self.config = config
        self.utils = utils
        self.log = logger or get_logger()
        self._file_index = None

    def reset_index(self):
        """Drop the batch-scoped file index used for legacy normal maps."""
        self._file_index = None

    def convert(self, source_mat, target_mat, source_renderer, target_renderer):
        """Convert bump/normal.

        Returns a :class:`core.conversion.results.TransferOutcome`; ``ok`` False on a
        critical conversion step.  Object-space normal maps that the target
        cannot express are reported through ``issues`` instead of silently
        becoming tangent-space maps.
        """
        src_bn_config = self.config.get_bump_normal_config(source_renderer)
        tgt_bn_config = self.config.get_bump_normal_config(target_renderer)

        if not src_bn_config or not tgt_bn_config:
            self.log.skip(
                f"Bump/Normal conversion skipped: no config "
                f"(src={source_renderer}, tgt={target_renderer})",
                source=_SOURCE,
                nodes=(source_mat, target_mat),
            )
            return TransferOutcome()

        src_bn_info, collect_ok = self._collect(source_mat, src_bn_config)
        if not collect_ok:
            self.log.error(
                f"Bump/Normal collection failed for {source_mat}",
                source=_SOURCE, nodes=(source_mat,),
            )
            return TransferOutcome(
                ok=False,
                critical=[f"failed to collect bump/normal data from {source_mat}"])
        if not src_bn_info:
            self.log.skip(f"No source bump/normal data found on {source_mat}", source=_SOURCE, nodes=(source_mat,))
            return TransferOutcome()

        bump_info = src_bn_info.get("bump")
        normal_info = src_bn_info.get("normal")

        info = bump_info or normal_info
        if not info:
            self.log.skip(f"No usable bump/normal mapping collected from {source_mat}", source=_SOURCE, nodes=(source_mat,))
            return TransferOutcome()

        node = info.pop("bn_node", None)
        base_name = node if node else source_mat
        is_normal_mode = info.get("is_normal", False)
        tgt_mapping = tgt_bn_config.normal if is_normal_mode else tgt_bn_config.bump

        return self._do_convert(
            info, target_mat, tgt_mapping,
            target_renderer, is_normal=is_normal_mode, source_name=base_name
        )

    def reuse_existing(self, source_mat, new_mat, source_renderer):
        """Same-renderer path: reuse the existing bump/normal node.

        Returns a :class:`core.conversion.results.TransferOutcome`.
        """
        src_bn_config = self.config.get_bump_normal_config(source_renderer)
        if not src_bn_config:
            self.log.skip(f"No bump/normal config for source renderer {source_renderer}", source=_SOURCE, nodes=(source_mat, new_mat))
            return TransferOutcome()

        try:
            source_type = self.utils.identify_node_type(source_mat, logger=self.log)
        except Exception as exc:
            self.log.warn(f"Failed to identify source material {source_mat}: {exc}", source=_SOURCE, nodes=(source_mat,))
            return TransferOutcome(ok=False, critical=[f"failed to identify {source_mat}: {exc}"])
        src_mat_config = self.config.get_material_config(source_type)
        if not src_mat_config:
            self.log.warn(f"No material config for {source_type}", source=_SOURCE, nodes=(source_mat,))
            return TransferOutcome(ok=False, critical=[f"no material config for {source_type}"])
        src_bump_attr = src_mat_config.attr_map.get("normal_bump", "")
        if not src_bump_attr:
            self.log.skip(f"Source material {source_mat} has no normal_bump mapping", source=_SOURCE, nodes=(source_mat,))
            return TransferOutcome()

        try:
            target_type = self.utils.identify_node_type(new_mat, logger=self.log)
        except Exception as exc:
            self.log.warn(f"Failed to identify target material {new_mat}: {exc}", source=_SOURCE, nodes=(new_mat,))
            return TransferOutcome(ok=False, critical=[f"failed to identify {new_mat}: {exc}"])
        new_mat_config = self.config.get_material_config(target_type)
        if not new_mat_config:
            self.log.warn(f"No material config for {target_type}", source=_SOURCE, nodes=(new_mat,))
            return TransferOutcome(ok=False, critical=[f"no material config for {target_type}"])
        new_bump_attr = new_mat_config.attr_map.get("normal_bump", "")
        if not new_bump_attr:
            self.log.skip(f"Target material {new_mat} has no normal_bump mapping", source=_SOURCE, nodes=(new_mat,))
            return TransferOutcome()

        try:
            conns = cmds.listConnections(f"{source_mat}.{src_bump_attr}", source=True, destination=False) or []
            if not conns:
                self.log.skip(f"No source bump connection on {source_mat}.{src_bump_attr}", source=_SOURCE, nodes=(source_mat,))
                return TransferOutcome()
            src_node = conns[0]
            out_attr = self._resolve_source_output(src_node, src_bn_config.bump.output)
            cmds.connectAttr(f"{src_node}.{out_attr}",
                             f"{new_mat}.{new_bump_attr}", force=True)
            self.log.info(
                f"Bump/Normal: reconnected existing {src_node} -> {new_mat}.{new_bump_attr}",
                source=_SOURCE,
                nodes=(src_node, new_mat),
                event="bump_normal",
                details={
                    "category": "bump_normal",
                    "action": "reuse",
                    "kind": "unknown",
                    "node": src_node,
                    "material": new_mat,
                    "source_material": source_mat,
                    "target_material": new_mat,
                    "shared": True,
                    "impact_uncertain": True,
                    "impact": (
                        "Reused existing bump/normal node; the source and converted "
                        "materials share this node and its exact downstream scope "
                        "was not re-inspected."),
                },
            )
            return TransferOutcome()
        except Exception as exc:
            self.log.warn(f"Bump/Normal reuse failed for {source_mat} -> {new_mat}: {exc}", source=_SOURCE, nodes=(source_mat, new_mat))
            return TransferOutcome(ok=False, critical=[f"bump/normal reuse failed: {exc}"])

    def _resolve_source_output(self, src_node, fallback_attr):
        """Output attribute of an existing bump/normal node.

        Shared types and standard nodes expose the renderer's bump-segment
        output, but legacy nodes such as ``RedshiftNormalMap`` expose a
        different output (``outDisplacementVector``). The actual node type is
        resolved first and its configured output is used when available.
        """
        try:
            src_type = cmds.nodeType(src_node)
        except Exception as exc:
            self.log.warn(
                f"Failed to identify source bump/normal node {src_node}: {exc}",
                source=_SOURCE, nodes=(src_node,),
            )
            return fallback_attr
        _, mapping = self.config.find_bn_renderer(src_type)
        if mapping is not None and mapping.output:
            return mapping.output
        return fallback_attr

    def _collect(self, source_mat, src_bn_config):
        result = {}
        ok = True

        reader = BumpReader(cmds, self._warn_read)
        standalone_segments = []
        for key, seg in (("bump", src_bn_config.bump), ("normal", src_bn_config.normal)):
            if seg is None:
                continue
            if seg.is_material_attribute:
                data = reader.material_input(source_mat, seg, key)
                if data:
                    result[key] = data
                else:
                    self.log.debug(f"Source {key} material attribute skipped on {source_mat}", source=_SOURCE, nodes=(source_mat,))
            else:
                standalone_segments.append(key)

        if standalone_segments:
            bn_node = self._find_bn_node(source_mat)
            if bn_node is None:
                self.log.debug(f"No bump/normal node found on {source_mat}", source=_SOURCE, nodes=(source_mat,))
            else:
                # A shared node type (bump2d / RedshiftBumpMap) reports its real
                # mode itself via ``is_normal``; collect it once and file it under
                # that key instead of walking it once per segment.
                data, seg_ok = self._collect_node(bn_node, reader, standalone_segments[0])
                if not seg_ok:
                    ok = False
                if data:
                    actual_key = "normal" if data.get("is_normal") else "bump"
                    result[actual_key] = data

        self.log.debug(
            f"Bump/Normal collection result for {source_mat}: {sorted(result.keys())}",
            source=_SOURCE,
            nodes=(source_mat,),
        )
        return result, ok

    def _warn_read(self, node, plug, kind, exc):
        self.log.warn(f"Failed to read bump/normal {kind} on {plug}: {exc}",
                      source=_SOURCE, nodes=(node,))

    def _collect_node(self, bn_node, reader, mode):
        node_type = cmds.nodeType(bn_node)
        renderer, mapping = self.config.find_bn_renderer(node_type)
        if mapping is None:
            self.log.warn(f"Unknown bump/normal node type {node_type}",
                          source=_SOURCE, nodes=(bn_node,))
            return None, True
        if mapping.path:
            return self._collect_embedded_path_node(bn_node, mapping, reader)

        data = reader.node_input(
            bn_node, node_type, self.config.get_bump_normal_config(renderer), mode)
        data["bn_node"] = bn_node
        self.log.debug(
            f"Collected bump/normal node {bn_node}: type={node_type}, "
            f"renderer={renderer}, is_normal={data['is_normal']}, "
            f"space={data['normal_space']}, scale={data['scale']}",
            source=_SOURCE, nodes=(bn_node,))
        return data, True

    def _collect_embedded_path_node(self, bn_node, bn_cfg, reader):
        """Collect a legacy node whose texture path is stored inside the node.

        ``RedshiftNormalMap`` keeps the bitmap path in ``tex0`` and has no
        upstream connection, so the path is materialized as a Maya ``file`` node
        (plus a ``place2dTexture``) whose output becomes the generic
        ``input_plug``; downstream conversion logic is left untouched.

        Returns ``(data, ok)``: ``ok=False`` marks a critical materialization
        failure so the caller fails the conversion instead of silently skipping
        it.
        """
        try:
            path = cmds.getAttr(f"{bn_node}.{bn_cfg.path}")
        except Exception as exc:
            self.log.error(
                f"Failed to read embedded texture path {bn_node}.{bn_cfg.path}: {exc}",
                source=_SOURCE, nodes=(bn_node,),
            )
            return None, False

        if not path:
            self.log.skip(
                f"{bn_node} has an empty embedded texture path ({bn_cfg.path}); skipped",
                source=_SOURCE, nodes=(bn_node,),
            )
            return None, True

        file_node, ok = self._build_file_from_path(bn_node, path, bn_cfg)
        if file_node is None:
            return None, ok

        scale_val = reader.scale(bn_node, bn_cfg)
        file_source = bn_cfg.file_source or "outColor"
        input_plug = f"{file_node}.{file_source}"

        self.log.debug(
            f"Collected embedded-path node {bn_node}: path={path!r}, "
            f"file={file_node}, is_normal=True",
            source=_SOURCE, nodes=(bn_node, file_node),
        )
        return {
            "bn_node": bn_node,
            "scale": scale_val,
            "input_plug": input_plug,
            "is_normal": True,
            # The legacy node has no space switch; its normal maps are tangent
            # space by convention.
            "normal_space": "tangent",
        }, True

    def _build_file_from_path(self, bn_node, path, bn_cfg):
        """Materialize an embedded texture path as a ``file`` node.

        Returns ``(file_node, ok)``. ``file_node`` is ``None`` when
        materialization failed and ``ok`` is False for critical failures (node
        creation, missing/unusable place2dTexture, path write, or any
        place2dTexture connection) so incomplete wiring never masquerades as a
        successful conversion. Nodes created before the failure are left in the
        scene (old nodes are never deleted) and stay tagged, so a later retry can
        repair their UV chain instead of duplicating them.
        """
        existing = self._find_existing_embedded_file(bn_node, path)
        if existing is not None:
            self.log.debug(
                f"Reusing existing file node {existing} for {bn_node}",
                source=_SOURCE, nodes=(bn_node, existing),
                event="node_create",
                details={
                    "category": "bump_normal",
                    "action": "reuse",
                    "node": existing,
                    "helper": "file",
                    "shared": True,
                    "impact": "Existing materialized normal texture file node reused.",
                },
            )
            return existing, True

        p2d = self._find_place2d(bn_node)
        if p2d is None:
            p2d = self._create_place2d(bn_node)
        if p2d is None:
            # Without a place2dTexture the file node has no UV source: that is a
            # critical materialization failure, not a cosmetic one.
            self.log.error(
                f"Could not create or reuse a place2dTexture for {bn_node}; "
                f"refusing to build an incomplete normal chain",
                source=_SOURCE, nodes=(bn_node,),
            )
            return None, False

        try:
            file_node = cmds.shadingNode("file", asTexture=True, name="tex_" + bn_node)
        except Exception as exc:
            self.log.error(
                f"Failed to create file node for {bn_node}: {exc}",
                source=_SOURCE, nodes=(bn_node,),
            )
            return None, False
        self.log.debug(
            f"Created file node {file_node} for {bn_node}",
            source=_SOURCE, nodes=(file_node,),
            event="node_create",
            details={
                "category": "bump_normal",
                "action": "create",
                "node": file_node,
                "helper": "file",
            },
        )
        self._tag_embedded_file(file_node, bn_node)
        if self._file_index is not None and file_node not in self._file_index:
            # Keep the batch-scoped index fresh: the same legacy node is collected
            # once per bump/normal segment, and the second pass must reuse this
            # node instead of materializing a duplicate.
            self._file_index.append(file_node)

        failed = False
        try:
            cmds.setAttr(f"{file_node}.fileTextureName", path, type="string")
        except Exception as exc:
            failed = True
            self.log.error(
                f"Failed to set {file_node}.fileTextureName={path!r}: {exc}",
                source=_SOURCE, nodes=(file_node,),
            )

        for src_attr, dst_attr in P2D_CONNECTIONS:
            try:
                if cmds.isConnected(f"{p2d}.{src_attr}", f"{file_node}.{dst_attr}"):
                    continue
                cmds.connectAttr(f"{p2d}.{src_attr}", f"{file_node}.{dst_attr}", force=True)
            except Exception as exc:
                failed = True
                self.log.error(
                    f"Failed to connect {p2d}.{src_attr} -> {file_node}.{dst_attr}: {exc}",
                    source=_SOURCE, nodes=(p2d, file_node),
                )

        if failed:
            return None, False
        return file_node, True

    def _file_nodes(self):
        """Batch-scoped list of ``file`` nodes (invalidated by ``reset_index``)."""
        if self._file_index is None:
            try:
                self._file_index = list(cmds.ls(type="file") or [])
            except Exception as exc:
                self.log.warn(f"Failed to list file nodes: {exc}", source=_SOURCE)
                self._file_index = []
        return self._file_index

    def _tag_embedded_file(self, file_node, bn_node):
        """Record ownership on the materialized file node (best effort)."""
        try:
            if not cmds.attributeQuery(_EMBEDDED_MARKER, node=file_node, exists=True):
                cmds.addAttr(file_node, longName=_EMBEDDED_MARKER, dataType="string")
            cmds.setAttr(f"{file_node}.{_EMBEDDED_MARKER}", bn_node, type="string")
        except Exception as exc:
            self.log.warn(
                f"Failed to tag {file_node} with {_EMBEDDED_MARKER}: {exc}; "
                f"reuse falls back to name + path matching",
                source=_SOURCE, nodes=(file_node,),
            )

    def _embedded_source_of(self, file_node):
        try:
            if not cmds.attributeQuery(_EMBEDDED_MARKER, node=file_node, exists=True):
                return None
            return cmds.getAttr(f"{file_node}.{_EMBEDDED_MARKER}") or None
        except Exception as exc:
            self.log.warn(
                f"Failed to read {_EMBEDDED_MARKER} on {file_node}: {exc}",
                source=_SOURCE, nodes=(file_node,),
            )
            return None

    def _uv_chain_complete(self, file_node):
        """Every P2D-driven input of *file_node* is fed by a place2dTexture."""
        for _src_attr, dst_attr in P2D_CONNECTIONS:
            try:
                conns = cmds.listConnections(
                    f"{file_node}.{dst_attr}", source=True, destination=False,
                    plugs=True) or []
            except Exception as exc:
                self.log.warn(
                    f"Failed to query {file_node}.{dst_attr}: {exc}",
                    source=_SOURCE, nodes=(file_node,),
                )
                return False
            if not conns:
                self.log.debug(
                    f"{file_node}.{dst_attr} has no UV source; chain incomplete",
                    source=_SOURCE, nodes=(file_node,),
                )
                return False
            node = conns[0].split(".", 1)[0]
            try:
                if cmds.nodeType(node) != "place2dTexture":
                    return False
            except Exception as exc:
                self.log.warn(
                    f"Failed to identify UV node {node}: {exc}",
                    source=_SOURCE, nodes=(node,),
                )
                return False
        return True

    def _repair_uv_chain(self, file_node, bn_node):
        """Reconnect a previously failed file node to a place2dTexture."""
        p2d = self._find_place2d(bn_node) or self._find_place2d(file_node)
        if p2d is None:
            p2d = self._create_place2d(bn_node)
        if p2d is None:
            return False

        repaired = True
        for src_attr, dst_attr in P2D_CONNECTIONS:
            try:
                if cmds.isConnected(f"{p2d}.{src_attr}", f"{file_node}.{dst_attr}"):
                    continue
                cmds.connectAttr(f"{p2d}.{src_attr}", f"{file_node}.{dst_attr}", force=True)
            except Exception as exc:
                repaired = False
                self.log.warn(
                    f"Failed to repair {p2d}.{src_attr} -> {file_node}.{dst_attr}: {exc}",
                    source=_SOURCE, nodes=(p2d, file_node),
                )
        if repaired:
            self.log.info(
                f"Repaired UV chain for {file_node} using {p2d}",
                source=_SOURCE, nodes=(file_node, p2d),
            )
        return repaired

    def _find_existing_embedded_file(self, bn_node, path):
        """Reusable file node for *bn_node* + *path*, or None.

        Reuse requires a complete P2D chain and unambiguous ownership: a node
        tagged with this legacy source wins, an untagged node only qualifies when
        its name prefix, path and UV chain all match (legacy scenes).  A tagged
        node with a broken chain is repaired instead of being reused as-is.
        """
        prefix = "tex_" + bn_node
        for node in self._file_nodes():
            if not (node == prefix or (node.startswith(prefix)
                                       and node[len(prefix):].isdigit())):
                continue
            try:
                if cmds.getAttr(f"{node}.fileTextureName") != path:
                    continue
            except Exception as exc:
                self.log.warn(
                    f"Failed to read {node}.fileTextureName: {exc}",
                    source=_SOURCE, nodes=(node,),
                )
                continue

            tagged_source = self._embedded_source_of(node)
            if tagged_source is not None:
                if tagged_source != bn_node:
                    self.log.debug(
                        f"File node {node} belongs to {tagged_source}, not {bn_node}",
                        source=_SOURCE, nodes=(node, bn_node),
                    )
                    continue
                if self._uv_chain_complete(node):
                    return node
                if self._repair_uv_chain(node, bn_node):
                    return node
                self.log.warn(
                    f"Reusable file node {node} has an unrepairable UV chain; "
                    f"a new node will be created",
                    source=_SOURCE, nodes=(node,),
                )
                continue

            if self._uv_chain_complete(node):
                self.log.debug(
                    f"Reusing untagged file node {node} (name + path + UV chain match)",
                    source=_SOURCE, nodes=(node,),
                )
                return node
            self.log.debug(
                f"Untagged file node {node} has an incomplete UV chain; not reused",
                source=_SOURCE, nodes=(node,),
            )
        return None

    def _find_place2d(self, bn_node):
        try:
            conns = cmds.listConnections(f"{bn_node}.uvCoord", source=True, plugs=True) or []
        except Exception as exc:
            self.log.warn(
                f"Failed to query uvCoord upstream on {bn_node}: {exc}",
                source=_SOURCE, nodes=(bn_node,),
            )
            return None
        for conn in conns:
            node = conn.split(".", 1)[0]
            try:
                if cmds.nodeType(node) == "place2dTexture":
                    self.log.debug(
                        f"Reusing existing place2dTexture {node} from {bn_node}",
                        source=_SOURCE, nodes=(bn_node, node),
                        event="node_create",
                        details={
                            "category": "bump_normal",
                            "action": "reuse",
                            "node": node,
                            "helper": "place2dTexture",
                            "shared": True,
                        },
                    )
                    return node
            except Exception as exc:
                self.log.warn(
                    f"Failed to identify node type for {node}: {exc}",
                    source=_SOURCE, nodes=(node,),
                )
        return None

    def _create_place2d(self, bn_node):
        try:
            p2d = cmds.shadingNode("place2dTexture", asUtility=True, name="p2d_" + bn_node)
        except Exception as exc:
            self.log.error(
                f"Failed to create place2dTexture for {bn_node}: {exc}",
                source=_SOURCE, nodes=(bn_node,),
            )
            return None
        self.log.debug(
            f"Created place2dTexture {p2d} for {bn_node}",
            source=_SOURCE, nodes=(bn_node, p2d),
            event="node_create",
            details={
                "category": "bump_normal",
                "action": "create",
                "node": p2d,
                "helper": "place2dTexture",
            },
        )
        return p2d

    def _find_bn_node(self, material):
        try:
            material_type = self.utils.identify_node_type(material, logger=self.log)
        except Exception as exc:
            self.log.warn(f"Failed to identify material {material}: {exc}", source=_SOURCE, nodes=(material,))
            return None

        common_config = self.config.get_material_config(material_type)
        if common_config:
            bump_attr_name = common_config.attr_map.get("normal_bump", "")
            if bump_attr_name:
                try:
                    conns = cmds.listConnections(f"{material}.{bump_attr_name}",
                                                 source=True, destination=False) or []
                    for conn in conns:
                        if cmds.nodeType(conn) in self.config.get_all_bn_types():
                            self.log.debug(f"Found bump/normal node {conn} on {material}.{bump_attr_name}", source=_SOURCE, nodes=(conn, material))
                            return conn
                except Exception as exc:
                    self.log.warn(
                        f"Failed to list bump/normal connections on {material}.{bump_attr_name}: {exc}",
                        source=_SOURCE,
                        nodes=(material,),
                    )

        try:
            return find_connected_bn_node(material, self.config, cmds, self.log)
        except Exception as exc:
            self.log.warn(f"Cannot inspect inputs on {material}: {exc}",
                          source=_SOURCE, nodes=(material,))
            return None

    def _do_convert(self, bn_info, target_mat, tgt_mapping,
                    target_renderer, is_normal, source_name):
        outcome = TransferOutcome()
        if not tgt_mapping:
            self.log.skip(
                f"Target renderer {target_renderer} has no "
                f"{'normal' if is_normal else 'bump'} mapping",
                source=_SOURCE,
                nodes=(target_mat,),
            )
            return outcome

        input_plug = bn_info.get("input_plug")
        if not input_plug:
            message = "Bump/Normal conversion skipped: no input connection; check embedded texture paths"
            self.log.warn(
                message,
                source=_SOURCE,
                nodes=(target_mat,),
                event="diagnostic",
                details={
                    "reason_code": "bump_input_missing",
                    "critical": False,
                    "material": target_mat,
                    "channel": "normal" if is_normal else "bump",
                    "detail": message,
                },
            )
            outcome.issues.append(message)
            return outcome

        source_space = bn_info.get("normal_space")
        if is_normal and source_space == "object" and not tgt_mapping.supported_spaces:
            outcome.issues.append(
                f"{target_renderer}: object-space normal not representable on this "
                f"target; its default normal space is used")
            self.log.warn(
                f"Target {target_renderer} cannot express object-space normals; "
                f"the map will be interpreted in the renderer default space",
                source=_SOURCE, nodes=(target_mat,),
                event="diagnostic",
                details={
                    "reason_code": "normal_space_unsupported",
                    "critical": False,
                    "material": target_mat,
                    "channel": "normal",
                    "source_space": source_space,
                    "target_renderer": target_renderer,
                },
            )

        if tgt_mapping.is_material_attribute:
            self._convert_to_material(bn_info, target_mat, tgt_mapping, input_plug,
                                      outcome, source_space, is_normal=is_normal)
        else:
            self._convert_to_node(bn_info, target_mat, tgt_mapping,
                                  target_renderer, is_normal, source_name, input_plug,
                                  outcome, source_space)
        return outcome

    def _apply_normal_mode(self, node, mapping, source_space, outcome):
        """Write the mode switch while preserving the source normal space."""
        if not mapping.is_normal:
            return
        value = mapping.mode_value_for_space(source_space)
        if value is None:
            value = mapping.effective_mode_value()
            if value is None:
                return
            if source_space:
                outcome.issues.append(
                    f"{node}: {source_space}-space normal not supported by this "
                    f"target; wrote mode {value!r}")
        try:
            cmds.setAttr(f"{node}.{mapping.is_normal}", value)
            self.log.debug(
                f"Set {node}.{mapping.is_normal} = {value!r} (space={source_space or 'unknown'})",
                source=_SOURCE,
                nodes=(node,),
            )
        except Exception as exc:
            outcome.ok = False
            outcome.critical.append(f"failed to set mode on {node}: {exc}")
            self.log.warn(f"Failed to set is_normal on {node}: {exc}", source=_SOURCE, nodes=(node,))

    def _convert_to_material(self, bn_info, target_mat, tgt_mapping, input_plug,
                             outcome, source_space, is_normal=False):
        scale_attr = tgt_mapping.scale
        input_attr = tgt_mapping.input

        if scale_attr and bn_info.get("scale") is not None:
            try:
                cmds.setAttr(f"{target_mat}.{scale_attr}", bn_info["scale"])
                self.log.debug(f"Set {target_mat}.{scale_attr} = {bn_info['scale']!r}", source=_SOURCE, nodes=(target_mat,))
            except Exception as exc:
                outcome.ok = False
                outcome.critical.append(f"failed to set scale {scale_attr} on {target_mat}: {exc}")
                self.log.warn(f"Failed to set scale [{scale_attr}] on {target_mat}: {exc}", source=_SOURCE, nodes=(target_mat,))

        if input_attr:
            if self.utils.smart_connect(input_plug, f"{target_mat}.{input_attr}", logger=self.log):
                self.log.debug(f"Connected bump/normal input {input_plug} -> {target_mat}.{input_attr}", source=_SOURCE, nodes=(self.utils.node_name_from_plug(input_plug), target_mat))
            else:
                outcome.ok = False
                outcome.critical.append(f"failed to connect {input_plug} -> {target_mat}.{input_attr}")
                self.log.warn(f"Failed to connect {input_plug} -> {target_mat}.{input_attr}", source=_SOURCE, nodes=(self.utils.node_name_from_plug(input_plug), target_mat))

        self._apply_normal_mode(target_mat, tgt_mapping, source_space, outcome)

        if outcome.ok:
            self.log.info(
                "Bump/Normal: converted to material attributes",
                source=_SOURCE, nodes=(target_mat,),
                event="bump_normal",
                details={
                    "category": "normal" if is_normal else "bump",
                    "action": "create",
                    "kind": "normal" if is_normal else "bump",
                    "node": target_mat,
                    "material": target_mat,
                    "channel": "normal_bump",
                    "mode": "material_attribute",
                },
            )
        else:
            self.log.warn(
                "Bump/Normal: material-attribute conversion incomplete",
                source=_SOURCE, nodes=(target_mat,),
                event="diagnostic",
                details={
                    "reason_code": "bump_normal_incomplete",
                    "critical": True,
                    "material": target_mat,
                    "channel": "normal" if is_normal else "bump",
                },
            )

    def _convert_to_node(self, bn_info, target_mat, tgt_mapping,
                         target_renderer, is_normal, source_name, input_plug,
                         outcome, source_space):
        renderer_short = self.config.get_renderer_short_name(target_renderer)
        bn_suffix = "_" + renderer_short + ("Nrm" if is_normal else "Bump")
        try:
            bn_node = cmds.shadingNode(tgt_mapping.node_type, asUtility=True,
                                       name=source_name + bn_suffix)
        except Exception as exc:
            outcome.ok = False
            outcome.critical.append(f"failed to create {tgt_mapping.node_type}: {exc}")
            self.log.error(f"Failed to create {tgt_mapping.node_type}: {exc}", source=_SOURCE, nodes=(target_mat,))
            return
        self.log.debug(f"Created bump/normal node {bn_node}", source=_SOURCE, nodes=(bn_node,))

        if tgt_mapping.scale and bn_info.get("scale") is not None:
            try:
                cmds.setAttr(f"{bn_node}.{tgt_mapping.scale}", bn_info["scale"])
                self.log.debug(f"Set {bn_node}.{tgt_mapping.scale} = {bn_info['scale']!r}", source=_SOURCE, nodes=(bn_node,))
            except Exception as exc:
                outcome.ok = False
                outcome.critical.append(f"failed to set scale on {bn_node}: {exc}")
                self.log.warn(f"Failed to set scale on {bn_node}: {exc}", source=_SOURCE, nodes=(bn_node,))

        if tgt_mapping.input:
            if self.utils.smart_connect(input_plug, f"{bn_node}.{tgt_mapping.input}", logger=self.log):
                self.log.debug(
                    f"Connected bump/normal source {input_plug} -> {bn_node}.{tgt_mapping.input}",
                    source=_SOURCE,
                    nodes=(self.utils.node_name_from_plug(input_plug), bn_node),
                )
            else:
                outcome.ok = False
                outcome.critical.append(f"failed to connect {input_plug} -> {bn_node}.{tgt_mapping.input}")
                self.log.warn(
                    f"Failed to connect {input_plug} -> {bn_node}.{tgt_mapping.input}",
                    source=_SOURCE,
                    nodes=(self.utils.node_name_from_plug(input_plug), bn_node),
                )

        self._apply_normal_mode(bn_node, tgt_mapping, source_space, outcome)

        try:
            target_type = cmds.nodeType(target_mat)
        except Exception as exc:
            outcome.ok = False
            outcome.critical.append(f"failed to identify target material {target_mat}: {exc}")
            self.log.warn(f"Failed to identify target material {target_mat}: {exc}", source=_SOURCE, nodes=(target_mat,))
            return
        common_config = self.config.get_material_config(target_type)
        if common_config:
            bump_attr = common_config.attr_map.get("normal_bump", "")
            if bump_attr:
                try:
                    cmds.connectAttr(f"{bn_node}.{tgt_mapping.output}",
                                     f"{target_mat}.{bump_attr}", force=True)
                    self.log.info(
                        f"Bump/Normal: connected {bn_node} -> {target_mat}.{bump_attr}",
                        source=_SOURCE,
                        nodes=(bn_node, target_mat),
                    )
                except Exception as exc:
                    outcome.ok = False
                    outcome.critical.append(f"failed to connect {bn_node} -> {target_mat}.{bump_attr}: {exc}")
                    self.log.warn(f"Failed to connect {bn_node} -> {target_mat}.{bump_attr}: {exc}", source=_SOURCE, nodes=(bn_node, target_mat))

        if outcome.ok:
            self.log.info(
                f"Bump/Normal: converted to {tgt_mapping.node_type} node",
                source=_SOURCE, nodes=(bn_node, target_mat),
                event="bump_normal",
                details={
                    "category": "normal" if is_normal else "bump",
                    "action": "create",
                    "kind": "normal" if is_normal else "bump",
                    "node": bn_node,
                    "material": target_mat,
                    "channel": "normal_bump",
                    "mode": "node",
                    "node_type": tgt_mapping.node_type,
                    "normal_space": source_space,
                },
            )
        else:
            self.log.warn(
                f"Bump/Normal: conversion to {tgt_mapping.node_type} node incomplete",
                source=_SOURCE, nodes=(bn_node, target_mat),
                event="diagnostic",
                details={
                    "reason_code": "bump_normal_incomplete",
                    "critical": True,
                    "material": target_mat,
                    "node": bn_node,
                    "channel": "normal" if is_normal else "bump",
                },
            )
